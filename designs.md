# 복셀 프론티어 (Voxel Frontier) — UI/UX 및 구조 설계서 (`designs.md`)

> 문서 버전: `0.7.1` (거점·도로·다리·포탈·상점·안전지대 업그레이드 + Turn 7~11 감사 최종 `PASS` 반영) | 기준 문서: `spec.md` | 언어: 한국어 (`ko`)

---

## 1. 핵심 경험 (Core Experience)
- **시각 정체성**: 밝은 초원·파도치는 청록빛 강(수심 그라데이션·프레넬·해안 포말)·거친 회색 암석과 새하얀 설산·자발광 시안 수정지대가 어우러지는 **선명한 판타지 복셀(Vibrant Fantasy Voxel)** 세계. 인라인 GLSL 130 지형/수면 셰이더, `ATLAS_VERSION=3`(`32×32×2`) 고밀도 텍스처, 수관 그림자, 선형 안개 `(56.0, 118.0)`, 2차 감쇠 점광원 `(1.0, 0.08, 0.028)`, 바이옴 부유 입자·구름이 살아있는 공간감을 만듭니다.
- **공간감**: 스프링 감쇠 2.5D 직교(Orthographic) 쿼터뷰(`fov=22` 부드러운 줌 보간, 속도/탈것 룩어헤드, 대시 FOV 킥, 보스전 줌아웃, 착지 수직 딥, 제로-롤 피치 `35.264°`, 요 `45°/135°/225°/315°`)와 다관절 영웅/몬스터/보스·동적 높이 감쇠 방사형 접지 그림자가 입체감을 전달합니다.
- **손맛**: 무기 티어별 가산 슬래시 호 리본, 적 피격 플래시·질량/강인도 넉백, 짧은 히트 스톱(`30~55ms`), 방향성 트라우마 제곱 조화 쉐이크(`80~250ms`, 원거리 억제), 복셀 바운스 3D 파편, 16분할 충격파, 보스 AoE 지상 예고 링, 저체력·수중·보스·습격 방사형 화면 비네트가 경쾌한 핵&슬래시 피드백을 제공합니다.

## 2. 전체 화면 흐름 및 구조 다이어그램

```mermaid
flowchart LR
    TITLE["타이틀 화면 (TITLE)"] --> WORLD_SELECT["월드 선택/생성 (WORLD_SELECT)"]
    WORLD_SELECT --> PLAYING["게임 플레이 (PLAYING)"]
    PLAYING <--> INVENTORY["인벤토리/제작/강화 (INVENTORY, I/시설 F)"]
    PLAYING <--> STORAGE["보관함 (STORAGE, F)"]
    PLAYING <--> WAYPOINT["웨이포인트 (WAYPOINT, F)"]
    PLAYING <--> SHOP["도시 상점 (SHOP, F)"]
    PLAYING <--> PORTAL["포탈 이동 (PORTAL, F)"]
    PLAYING <--> INN["여관 휴식 (INN, F)"]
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
        APP["app.py (스프링 카메라·트라우마 쉐이크·PhysicsCue 브리지·상점/포탈/여관 배선)"]
        WR["world_renderer.py (settlement_nodes·6슬롯 PointLight 통합)"]
        ER["entity_renderer.py (npc_nodes·16m 이름표·접지 그림자)"]
        SH["shaders.py (GLSL 130, 지연 import)"]
        MB["mesh_builders.py (다관절/링/슬래시/우호 NPC 5역할, 지연 import)"]
        VFX["vfx.py (물리 VFX, 지연 import)"]
        HUD["hud.py / ui_theme.py (비네트·품질·안전지대/골드/거점 나침반·상점/포탈/여관 모달)"]
        AP["audio_player.py"]
        AT["atlas.py (v3, 32×32×2 = 256×256 + PIL 마스크)"]
    end
    subgraph Core["헤드리스 코어 계층 (순수 Python)"]
        SIM["simulation.py (코디네이터, 1,660 LOC, PhysicsCue 64/tick)"]
        SUB["persistence / landmarks / lifestyle / defense / transport / bosses / milestones / economy / settlements_runtime"]
        WORLD["generator / chunk / mesher / physics / settlements"]
        GAME["combat / inventory / crafting / day_night / save_store / entities"]
        CORE["config / math_utils / types (SHOP/PORTAL/INN, PhysicsCue) / events (34 EventKind)"]
        DATA["catalog.py (SURFACE_MATERIALS·MOB_PHYSICS) / i18n/ko.json (536 keys)"]
        SYNTH["audio/synth.py (v3, 29 WAV)"]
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
    WR --> SH
    ER --> MB
    ER --> VFX
    HUD --> AT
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
| `VIGNETTE_LOW_HP_RGB` | `(196, 24, 38)` (`#C41826`) | 저체력(`<30%`) 심박 펄스 비네트 RGB |
| `VIGNETTE_WATER_RGB` | `(24, 152, 198)` (`#1898C6`) | 수중 진입·잠수 청록 비네트 RGB |
| `VIGNETTE_BOSS_RGB` | `(30, 18, 46)` (`#1E122E`) | 활성 보스 조우 암보라 비네트 RGB |
| `VIGNETTE_RAID_RGB` | `(58, 16, 26)` (`#3A101A`) | 야간 습격 긴장감 비네트 RGB |
| `VIGNETTE_CALM_RGB` | `(14, 18, 28)` (`#0E121C`) | 평온 기본(알파 `0`) 비네트 RGB |
| `HOTBAR_HOVER_RGBA` | `color.rgba32(255, 255, 255, 25)` | 핫바 슬롯 호버 하이라이트 |
| `MINIMAP_CHEST_RGBA` | `(226, 174, 108, 255)` | 미니맵 보관함 마커 |
| `MINIMAP_RUIN_LOOT_RGBA` | `(251, 191, 36, 255)` | 미니맵 유적 전리품 상자 마커 |
| `MINIMAP_ARROW_RGBA` | `(255, 255, 255, 255)` | 미니맵 플레이어 `cam_yaw` 정면 시야 화살표 |
| `BG_SAFE_ZONE` / `BORDER_SAFE_ZONE` | `hex_color("#064E3B", 0.88)` / `#34D399FF` | 상단 중앙 안전지대 배지 배경 / 테두리·거점 나침반 |
| `GOLD_COLOR` | `#FACC15FF` | HUD 및 상점/여관 보유 골드(`G`) 강조 색 |
| `ACCENT_PORTAL` / `ACCENT_INN` | `#38E0F0FF` / `#F59E0BFF` | 포탈 모달 강조 색 / 여관 모달·아침 숙박 강조 색 |
| `MINIMAP_ROAD_RGBA` / `MINIMAP_BRIDGE_RGBA` | `(168, 152, 128, 255)` / `(196, 146, 88, 255)` | 미니맵 결정론적 도로 / 아치형 다리 오버레이 |
| `MINIMAP_CITY_RGBA` / `MINIMAP_VILLAGE_RGBA` / `MINIMAP_INN_RGBA` | `(255, 232, 110, 255)` / `(74, 222, 128, 255)` / `(251, 146, 60, 255)` | 미니맵 도시(3×3)·마을(2×2)·여관(2×2) 마커 및 종류별 외곽 방향 핍 (`MINIMAP_PLAYER_RGBA=(250,204,21,255)`와 RGB 구별) |
| `MINIMAP_PORTAL_RGBA` | `(168, 85, 247, 255)` | 미니맵 도시·마을 포탈 코어(1×1) 마커 |
| 환경 하늘/안개 (`day_night.py`, `world_renderer.py`) | 낮 `(0.49, 0.78, 0.95)` (`#7DC7F2`) / 노을 `(0.90, 0.56, 0.37)` (`#E68F5E`) / 밤 `(0.08, 0.11, 0.21)` (`#141C36`), 초기 안개 `rgb32(126, 200, 242)` (`#7EC8F2`), 선형 안개 범위 `(56.0, 118.0)` | 낮/노을/밤 앰비언트·안개 (`ui_theme.py` 외부 정의) |

### 3.2 HUD Z-레이어 규칙 (`render/hud.py`, 작은 Z 값이 앞쪽에 렌더링됨)
| 상수 | Z 값 | 용도 |
|---|---:|---|
| `_Z_VIGNETTE` | `0.025` | 화면 가장자리 방사형 비네트 (`self.root` 직속, 모든 HUD/모달/토스트 뒤편) |
| `_Z_SCREEN` | `0.0` | 타이틀 / 월드 선택 루트 |
| `_Z_PLAY` | `0.0` | 인게임 상시 HUD 루트 (`play_min_z = -0.015`, 패널 테두리 `+0.012`) |
| `_Z_MODAL` | `-0.10` | 인벤토리/보관함/웨이포인트/상점/포탈/여관/일시정지/마일스톤/승리 모달 |
| `_Z_TOAST` | `-0.20` | 상단 중앙 FIFO 토스트 큐 (모달 앞쪽 표시) |
| `_Z_HURT_FLASH` | `-0.25` | 최상단 피격 붉은 플래시 오버레이 (유휴 시 `enabled=False`) |
- 엄격한 불변식: `_Z_HURT_FLASH < _Z_TOAST < _Z_MODAL - 0.05 < play_min_z <= play_max_z < _Z_VIGNETTE`.

- **타이포그래피**: `NotoSansCJK-Regular.ttc` (Linux opentype → truetype) → `NanumGothic.ttf` (Linux) → `NotoSerifCJK-Bold.ttc` (Linux) → `C:/Windows/Fonts/malgun.ttf` (Windows) → `C:/Windows/Fonts/NanumGothic.ttf` (Windows) → `AppleSDGothicNeo.ttc` (macOS) 순 자동 탐색. 모두 실패 시 기본 폰트 폴백 + 경고 로그.
- **최소 텍스트 가독성**: `scale >= 0.42` (소형 메타·슬롯 배지), `scale >= 0.58` (일반 보조 라벨), 기본 HUD `scale >= 0.70`, 한국어 `n=3,4,5` 공백 제거 기준 약어 충돌 `0`건. 모든 상시 HUD 위젯은 변경 시에만 `.text`/`.color`/`.scale_x`를 기록(dirty-check)해 매 프레임 `TextNode` 재빌드를 방지한다.

## 4. 화면별 레이아웃 및 버튼 정책 (CTAs)

### 4.1 타이틀 화면 (`TITLE`)
- 중앙 카드: 게임 타이틀(`복셀 프론티어`), 부제, 버튼 2개(`시작하기`, `종료`).

### 4.2 월드 선택/생성 (`WORLD_SELECT`)
- 좌측: 저장된 월드 슬롯 목록(`>5`개 시 `이전`/`다음` 페이지네이션 + `page / total`), 행별 메타(`updated_at`, 플레이 시간, `Lv.{lv}`, `보스 {bosses}/3`), `불러오기` 및 2단계 확인 `삭제`(`_confirm_delete_slot`, 이탈 시 초기화).
- 우측: 월드 이름(`world.default_name='새 모험 월드'`), 시드 입력(`deterministic_seed()`), `새 월드 생성` (`Enter` 키로 제출 버튼 클로저 실행), `뒤로` (`Esc` 키로 `TITLE` 복귀).

### 4.3 인게임 HUD (`PLAYING`, 1280×720 기준)
- **좌상단**: `label.{hp,stamina,hunger}` 게이지, `Lv / XP`, 보유 골드(`골드 {gold}G`, `GOLD_COLOR`), 현재 공격력(버프 반영 수치 포함) 및 분리형 버프 배지(`공격`, `이속`), 개척 진행 요약 트래커(`보스 X/3  목표 Y/8  [J]`) 및 제단 가호 요약.
- **우상단**: 일차/시간 배지, 바이옴 이름, 좌표 `(x, y, z)`, 미니맵(`M` 확장 토글 — 4블록 격자 양자화 + `Chunk` 컬럼 캐시 + `Texture.apply()` 캐시, `BIOMES.ground_color`/`SEA_LEVEL` 기반, 도로/다리 오버레이를 플레이어 블록 델타 아래에 표시, 도시/마을/여관/포탈 마커 및 종류별 최인접 외곽 방향 핍(`seed=42` 기존 픽셀 계약 유지), 단일 패스 델타 검증 `_CANON_INT_RE`, 유적/보관함/시설/탈것/부활지/`N` 방위/`cam_yaw` 정면 시야 화살표 표시), 고대 수정지대 거리 힌트(`_minimap_biome_hint_txt`, `"수정"` 텍스트 보존) 및 그 아래 독립된 최인접 거점 나침반(`_minimap_settlement_hint_txt`, `"{kind} {dir} {dist}m"`).
- **상단 중앙**:
  - 생존 중인 보스(`active_boss(60.0)`) HP 바 (`P1`/`P2` 색상 전환).
  - 안전지대 배지(`안전지대 · {name}`, `BG_SAFE_ZONE`/`BORDER_SAFE_ZONE` — 보스전 비활성 + 안전지대 내부에서만 표시).
  - 야간 습격 배너 (남은 적 수 + `무피격`/`피격됨` 상태).
  - FIFO 토스트 큐 (최대 `4`개 동시 표시, 알파 페이드 아웃).
- **하단 중앙**:
  - 클릭 가능한 액티브 스킬 3슬롯 (`R` 회오리베기 / `V` 대지강타 / `C` 활력파동) — 기력 비용 및 쿨타임 표시 (`on_use_skill` 연동).
  - 핫바 `1~9` 슬롯 (전체 이름 안내, 충돌 없는 한국어 약어), 채굴 진행도 게이지, `[F] {대상}` 상호작용 프롬프트(`nearest_interactable` — 도시 상점/포탈/여관/우호 NPC/도시 공용 시설 포함, 탈것 근접 시 `[F] {탈것}  |  [X] 회수`), 낚시/탑승/건축 배지.

### 4.4 인벤토리 및 제작 패널 (`INVENTORY`, `I` 또는 시설 `F`)
- 시설 앞에서 `F` 입력 시 `app.py`가 `step()` 직전 `nearest_interactable().station_tab`을 예비 폴백으로 확보하되, `step()` 이후 `_station_tab_from_events(events)` 결과를 우선 적용해 `hud.open_inventory(initial_category=..., sim=sim)`으로 해당 탭을 즉시 오픈(`workbench→gear`, `furnace→smelt`, `cooking_pot→cook`, `alchemy_bench→alchemy`).
- 좌측: 백팩 `27`칸 + 핫바 `9`칸(무기/도구/갑옷 직접 장착 가능) + 장비 `3`칸(클릭 해제 `unequip`, 빈 슬롯 무반응) + `강화` 영역(비용/필요 수량/스탯 델타/스테이션 충족 조건 미리보기) + 선택 아이템/레시피 상세 툴팁(전 `79`종 `desc.*`).
- 우측: **8개 제작 카테고리 탭**(`전체`/`기초`/`시설`/`건축`/`제련`/`요리`/`연금`/`장비`), 레시피별 `보유/필요` 비율 표기(`craft_availability`) 및 비활성 사유(`{station} 필요`, `재료 부족`).

### 4.5 보관함 패널 (`STORAGE`, 상자에 `F`)
- 좌측 보관함 `18`칸(6×3), 우측 백팩 `27`칸 + 핫바 `9`칸 상호 이동 + **`백팩 모두 넣기`** 버튼(`on_deposit_all` → `deposit_all_to_chest`). 만석/빈 백팩/범위 밖 상태는 오류 SFX + 토스트로 안내.

### 4.6 일시정지 (`PAUSED`, `Esc`) & 개척 마일스톤 (`J`) & 승리 모달
- `PAUSED` (`(0.50, 0.74)` 11행 비겹침 패널): `계속하기`, `지금 저장`, `음소거`, `효과음`/`배경음` 볼륨 조절(`on_sfx_volume`, `on_bgm_volume`), **`그래픽 품질: 높음/보통`** 토글(`on_graphics_quality` → `app.set_graphics_quality()` → `world_renderer.set_quality()` + `entity_renderer.set_quality()`), `전체화면` 토글(`on_toggle_fullscreen`), `FPS 표시` 토글(기본 `OFF`, `on_toggle_fps`), `조작키 안내` 오버레이(`_keybinds_open` 상태에서 `Esc`는 `show_paused()`로 복귀), `타이틀로`(저장 시도 → 실패 시 로그 기록 및 안전한 안내 토스트 → `clear_transient_state()`).
- `MILESTONES` (`J`): 3대 보스/제단 안치 상태 + 8개 개척 마일스톤 완료/진행 힌트/보상(`Esc`로 닫고 `PLAYING` 유지).
- `VICTORY`: 3대 보스 전원 처치 시 **1회만** 오픈(`_victory_shown`, 이미 클리어된 월드 로드 시 건너뜀), 일차/레벨/보스/마일스톤 요약 + `계속 탐험하기`.

### 4.7 웨이포인트 (`WAYPOINT`, 석상 `F`) & 사망 화면 (`DEAD`, `hp <= 0`)
- `WAYPOINT`: `>6`개 시 페이지네이션 지원, 각 석상의 바이옴 이름과 현재 위치로부터 거리(`XXm`) 표시.
- `DEAD`: 묘비 생성 시 좌표 안내, 드랍 자원 없음 시 `label.dead_no_gravestone` 전용 안내 분기, `부활하기`(카메라/FX 초기화 + 카메라 스냅 + `initial_burst=True` + 앰비언트 재동기화). 사망 화면 전환 시 `_vignette` 엔티티 동일성을 유지한다.

### 4.8 도시 상점 (`SHOP`), 포탈 이동 (`PORTAL`), 여관 휴식 (`INN`) 모달
- **배치 및 하위 호환 계약**: `show_shop(sim)`, `show_portal(sim)`, `show_inn(sim)`은 `HudController` 내 `show_waypoint` 이후·`update_hud` 이전에 배치해 기존 `show_storage..show_waypoint` 소스 분할과 Pause 8버튼 레이아웃을 보존하며, `on_shop_buy`, `on_shop_sell`, `on_portal_travel`, `on_inn_rest` 4개 콜백은 모두 기본값 `None`으로 하위 호환을 보장한다. `Esc` 키로 닫고 모달 중 게임플레이 단축키(`I`/`E`/`M`/`1~9`/`F` 등)는 차단된다.
- **`show_shop(sim)` (`SHOP`, 도시 상점/상인 `F`)**: `(1.38, 0.80)` 패널에 거점명·보유 골드(`GOLD_COLOR`)·`구매`/`판매` 탭·페이지네이션(페이지당 6개)·우하단 공용 아이템 상세 툴팁(`_render_item_tooltip`)을 표시한다. 구매 탭은 `sim.shop_catalog()` 22종(재료 15 + 소비품 7)에 `구매 ×1`/`×5` 버튼(골드 부족 시 비활성)을 제공하고, 판매 탭은 핫바·배낭의 판매 가능 품목만 집계(장착 장비 및 보호 6종 제외)해 `판매 ×1`/`×5`/`모두 판매`(`min(owned, 999)` 상한)를 제공한다.
- **`show_portal(sim)` (`PORTAL`, 도시·마을 포탈/관리인 `F`)**: `sim.list_portals()`로 길가 여관을 제외한 모든 도시·마을을 페이지네이션 표시한다. 행마다 `[도시]`/`[마을]`·이름·바이옴·거리·좌표·상태(`[현재 위치]` 비활성 / `[방문함]`·`[미방문]` 모두 무료 `0G` 클릭 이동)를 표시한다.
- **`show_inn(sim)` (`INN`, 도시·마을·길가 여관/여관 주인 `F`)**: 현재 체력/기력/허기/골드 상태와 무료 회복·귀환지 지정 안내, `[휴식하기]`(`advance_to_morning=False`), `[아침까지 휴식]`(`advance_to_morning=True`, 야간 습격 생존 보상 미지급), `[닫기]` 버튼을 제공한다.

## 5. 타격 피드백 · 스프링 카메라 · 물리 VFX · 비네트 규칙
- **스프링 카메라 동역학 (`app.py`)**: 지수 감쇠 포커스 추종 + 속도/탑승 탈것 룩어헤드(`snap=True` 시 즉시 바이패스), 부드러운 `camera.fov` 보간(`[12.0, 38.0]`) + 대시 FOV 킥(`+1.8`) + 치명타 펀치(`-0.45`) + 보스전 줌아웃(`+2.2`), `player.land_impact` 및 `"land"` 큐 이중 착지 수직 딥.
- **히트 스톱 & 방향성 트라우마 제곱 쉐이크**: 히트 스톱 상한 `_MAX_HIT_STOP = 0.25`. `HIT`/`PLAYER_HURT`/`BOSS_SPAWN`/`BOSS_AOE`의 `knock_dir` 또는 이벤트 좌표를 반영한 3축 조화 진동 + `(t / dur)^2` 트라우마 감쇠(`HIT` `dist > 12.0` 및 `BOSS_AOE` `dist > 18.0`, 비정상/bool/비유한 좌표 시 억제; `respawn_player()`/`return_to_title()` 시 완전 0 초기화).
- **물리 VFX (`render/vfx.py`, `render/mesh_builders.py`)**: `world.is_solid` 스윕 바운스 3D 회전 파편, 무기 티어별 가산 슬래시 호 리본, 16분할 원형 충격파(`kind=="ring"` `1`개 계약 유지), 대시 시안 잔상, 보스 AoE 펄싱 적색 지상 예고 링, 6분절 현수선 낚싯줄, 채굴 균열 오버레이, 동적 높이 감쇠 방사형 접지 그림자.
- **방사형 화면 비네트 (`render/hud.py`)**: `build_vignette_image(128, rgb=(255, 255, 255))` 단일 텍스처 재사용(프레임당 할당 `0`). 우선순위 `저체력(<30%) 심박 펄스 > 수중 청록 > 활성 보스 > 야간 습격 > 평온(알파 0)`, `clear_transient_state()`/`show_title()` 시 초기화.
- **건축 고스트 프리뷰 & 범위 링**: `sim.can_place_active_at()` 기반으로 녹색(배치 가능)/적색(차단) 표시 + 설치 시 효과 범위 링(`arrow_turret=9.0`, `spike_trap=0.95`, `slow_trap=1.25`, `campfire=4.5`).
- **FIFO 토스트 큐 & 오류 피드백**: 최대 `4`개 동시 표시, 알파 페이드 아웃. 실패한 저장·제작·강화·보관·이동·회수·상점/포탈/여관 액션은 `error` SFX + 안전한 한국어 토스트를 표시(저장 실패 시 내부 예외 원문 미노출).

## 6. 데이터 연결 (`EventKind` 34종 → Render/UI/Audio 매핑)

> 모든 이벤트는 `core/events.py:EventKind(str, Enum)` `34`종으로 동결 유지되며 `app.py:_dispatch_events()`에서 34/34 전수 처리됩니다. `v0.7.0` 거점·상점·포탈·여관 액션 역시 기존 34종 이벤트와 29종 WAV(`SYNTH_VERSION=3`)를 재사용합니다: 상점 구매(`pickup` + `toast`), 상점 판매(`pickup` SFX + `toast`), 여관 휴식(`eat`/`milestone` SFX + `toast`), 포탈 이동(`teleport` → `waypoint` SFX + 수정 순간이동 파티클 + 카메라 스냅 + `initial_burst=True` + 환경음 갱신), 안전지대 진입·이탈(`toast`). `craft_recipe`/`upgrade_gear`/`reclaim_vehicle`의 이벤트는 `consume_pending_events()`로 플러시해 중복 효과음을 제거합니다.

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
| 13 | `hit` | `pos, damage, is_crit, hit_stop, is_enemy` (+ 선택 `knock_dir, knock_mag`) | 히트 플래시·숫자 팝업, 거리 감쇠 `hit` (`max_dist=28.0`), `dist <= 12.0` 방향성 트라우마 쉐이크/히트 스톱/치명타 FOV 펀치 |
| 14 | `level_up` | `level` | 금빛 파티클·플로팅 텍스트, `levelup` SFX |
| 15 | `pickup` | `item_id, qty` | 획득 플로팅 텍스트, `pickup` SFX |
| 16 | `player_dead` | `gravestone_pos` | `dead` SFX, 쉐이크 `(0.25, 0.30)`, `DEAD` 모달 |
| 17 | `player_hurt` | `damage, pos` (+ 선택 `knock_dir, knock_mag`) | `flash_hurt()` 붉은 플래시, `hurt` SFX, 방향성 트라우마 쉐이크 `(0.12, 0.24)` |
| 18 | `raid_start` | `day, count` | 적색 습격 경보 토스트/배너, `raid_horn` SFX |
| 19 | `skill_cast` | `skill_id, pos, radius` | 16분할 스킬 반경 링/파동 파티클, `skill` SFX |
| 20 | `teleport` | `origin, target` | 수정 순간이동 파티클, `waypoint` SFX (`resume_playing(play_sfx=False)`) |
| 21 | `toast` | `text` | 상단 중앙 FIFO 토스트 큐 추가 |
| 22 | `trap_trigger` | `x, y, z, kind` | 함정 스파크, 거리 감쇠 `hit` (`0.70`, `max_dist=24.0`), 쉐이크 없음 |
| 23 | `turret_shot` | `origin, target` | 머즐 플래시·지향 트레이서 화살, 거리 감쇠 `turret_shot` (`0.65`, `max_dist=26.0`), 쉐이크 없음 |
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

### 6.1 물리 연출 큐 (`PhysicsCue` 10종, `SimulationEngine.consume_physics_cues()`)
| # | `kind` | 발생 시점 | 렌더/카메라/오디오 반응 (`vfx.py` / `app.py`, 기존 `29` WAV만 재사용) |
|---:|---|---|---|
| 1 | `land` | 플레이어·엔티티 착지 (`land_speed`) | 착지 먼지 링, 카메라 수직 딥 임펄스, 강착지 미세 쉐이크, 감쇠 `place` SFX(쿨다운 `0.15s`) |
| 2 | `jump` | 지상/코요테 점프 이륙 | 이륙 먼지 퍼프 |
| 3 | `footstep` | 표면별 누적 보행 거리 도달 | 표면 색상(`SURFACE_MATERIALS`) 발자국 먼지 |
| 4 | `water_splash` | 수면 진입·찌 착수·투사체 입수 | 물방울 분수 + 수면 파문 링, 감쇠 `dash` SFX(쿨다운 `0.18s`) |
| 5 | `water_wake` | 수영·나룻배 주행 | 선미/이동 방향 V자 물결 파문 |
| 6 | `proj_impact` | 화살/바위/마법탄 DDA 표면 충돌 | 표면 법선 정렬 스파크 + 파편, 감쇠 `mine` SFX(쿨다운 `0.10s`) |
| 7 | `drop_bounce` | 아이템 드랍 지면 바운스 | 소형 착지 먼지/반짝임 |
| 8 | `rail_spark` | 광산 수레 고속 주행·선회 | 레일 마찰 불꽃, 감쇠 `mine` SFX(쿨다운 `0.20s`) |
| 9 | `mining_chip` | 채굴 진행 중 블록 조각 이탈 | 대상 블록 색상 3D 바운스 칩 파편 |
| 10 | `telegraph` | 보스 AoE `0.85s` 예고 시작 | 펄싱 적색 지상 예고 링 (`telegraph_radius`) |

## 7. 환경 · 비주얼 · 오디오 연계 요소 (M3 + G3~G5 + S3~S4)
- **다중 앰비언트 오디오 (`SYNTH_VERSION=3`, `29` WAV)**: `active_ambient_track()` 우선순위(`ambient_boss` > `ambient_night` > `ambient_forest`/`ambient_mountain`/`ambient_crystal`/`ambient_meadow`)에 따라 `PLAYING` 중 자동 전환(`return_to_title()` 시 `stop_ambient()`).
- **인라인 GLSL 130 셰이더 & 살아있는 월드 · 3D 거점 시설 (`shaders.py`, `world_renderer.py`, `atlas.py`)**: `ATLAS_VERSION=3` (`32×32×2` `256×256` RGBA) + `Filename.fromOsSpecific` 한글 경로 안전화, 선형 안개 `(56.0, 118.0)`, 2차 감쇠 점광원 `(1.0, 0.08, 0.028)`, 수면 파동 동기화(`WATER_WAVE_PARAMS`), 별도 애니메이션 패스(흔들리는 화염/불씨, 회전 부유 석상·제단, 바람 흔들림 작물, 경첩 문, 표적 추적 포탑, 묘비 빛 기둥 `1`개 유지), 바이옴 부유 입자(`36`)·고고도 구름(`10`)·별(`18`), `set_quality("high"|"medium")`. `settlement_nodes`/`_settlement_anim`으로 포탈 아치 소용돌이·부유 수정, 상점 천막·진열대, 여관 흔들림 등불·간판, 도시 공용 제작 시설, 안전지대 경계석·지형 순응 32분할 결계 링을 렌더링(정적 시설 `flatten_strong`)하고 인근 거점 등불을 6슬롯 `PointLight` 풀에 통합한다.
- **다관절 3D 모델 · 우호 NPC 5역할 & 물리 VFX (`mesh_builders.py`, `vfx.py`, `entity_renderer.py`)**: 다관절 영웅(`_hero_arm_l/r`, 호흡·스쿼시/스트레치·착석 `-80°`), 몬스터 5종·보스 3종 고유 실루엣, 우호 NPC 5역할(`shopkeeper`, `innkeeper`, `portal_keeper`, `villager`, `guard` — `npc_nodes`/`_npc_shadows` 호흡·근접 시선 회전·16m 거리 제한 빌보드 이름표·접지 그림자), 상세 탈것, 지향 투사체, 동적 높이 감쇠 접지 그림자, 바운스 3D 파편·무기 티어 슬래시 호·16분할 충격파·보스 예고 링·현수선 낚싯줄·채굴 균열, 풀 상한(`MAX_PARTICLES=120`, `MAX_FLOAT_TEXTS=24`).
- **미니맵 · 비네트 · 거점 모달 · UI 마감 (`hud.py`)**: 단일 텍스처 방사형 비네트, 안전지대 배지·골드 표시·최인접 거점 나침반, 미니맵 도로/다리/거점/포탈/외곽 핍, `show_shop`/`show_portal`/`show_inn` 모달, Pause `그래픽 품질` 토글(`ko.json` `536`키), 8개 제작 탭, 페이지네이션, `보유/필요` 비율과 강화 미리보기, 상세 툴팁, 야간 습격 배너, FIFO 토스트 큐.
