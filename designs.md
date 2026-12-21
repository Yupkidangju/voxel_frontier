# 복셀 프론티어 (Voxel Frontier) — UI/UX 및 구조 설계서 (`designs.md`)

> 문서 버전: `0.4.0` | 기준 문서: `spec.md` | 언어: 한국어 (`ko`)

---

## 1. 핵심 경험 (Core Experience)
- **시각 정체성**: 밝은 초원·투명한 청록빛 강·거친 회색 암석과 새하얀 설산·빛나는 시안 수정지대가 어우러지는 **선명한 판타지 복셀(Vibrant Fantasy Voxel)** 세계.
- **공간감**: 2.5D 직교(Orthographic) 쿼터뷰(`fov=22`, 피치 `38°`, 요 `45°/135°/225°/315°`)와 4단계 코너 AO 음영, 낮→노을→푸른 밤 조명 변화가 입체감을 전달한다.
- **손맛**: 무기 휘두르기 궤적, 적 피격 플래시, 짧은 히트 스톱(`30~55ms`), 미세 화면 흔들림(`80~120ms`), 데미지 숫자 팝업, 블록 채굴 파편 파티클로 경쾌한 핵&슬래시 타격감을 제공한다.

## 2. 전체 화면 흐름 및 구조 다이어그램

```mermaid
flowchart LR
    TITLE["타이틀 화면 (TITLE)"] --> WORLD_SELECT["월드 선택/생성 (WORLD_SELECT)"]
    WORLD_SELECT --> PLAYING["게임 플레이 (PLAYING)"]
    PLAYING <--> INVENTORY["인벤토리/제작/강화 (INVENTORY)"]
    PLAYING <--> STORAGE["보관함 (STORAGE)"]
    PLAYING <--> WAYPOINT["웨이포인트 (WAYPOINT)"]
    PLAYING <--> PAUSED["일시정지 (PAUSED)"]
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
    end
    subgraph Core["헤드리스 코어 계층 (순수 Python)"]
        SIM["simulation.py"]
        WORLD["generator / chunk / mesher / physics"]
        GAME["combat / inventory / crafting / day_night / save_store"]
        CORE["config / math_utils / types / events"]
        DATA["catalog.py / i18n/ko.json"]
        SYNTH["audio/synth.py"]
    end
    APP --> SIM
    APP --> CORE
    SIM --> WORLD
    SIM --> GAME
    SIM --> CORE
    WORLD --> DATA
    GAME --> DATA
    APP --> WR
    APP --> ER
    APP --> HUD
    APP --> AP
    AP --> SYNTH
```

## 3. 색상 및 타이포그래피 토큰 (`render/ui_theme.py`)

| 토큰 | 값 (RGBA/HEX) | 용도 |
|---|---|---|
| `bg_panel` | `#161B26D9` | HUD 패널/모달 배경 (딥 네이비 반투명) |
| `border_panel` | `#5C6F91FF` | 패널 테두리 |
| `border_gold` | `#E6B84CFF` | 선택된 핫바 슬롯 / 레벨업 / 강조 테두리 |
| `text_primary` | `#F4F6FAFF` | 기본 본문 텍스트 |
| `text_muted` | `#A7B4CCFF` | 보조 설명/단축키 |
| `hp_bar` | `#E04F5FFF` | 체력 게이지 |
| `stamina_bar` | `#39C07FFF` | 스태미나 게이지 |
| `hunger_bar` | `#E69F35FF` | 허기 게이지 |
| `xp_bar` | `#4DA6FFFF` | 경험치 게이지 |
| `accent_craft` | `#34A89BFF` | 제작 가능 버튼 |
| `accent_danger` | `#C93B4AFF` | 삭제/사망/습격 경고 |
| `sky_day` | `#7EC8F2` | 낮 하늘/안개 |
| `sky_dusk` | `#E68F5E` | 노을 하늘/안개 |
| `sky_night` | `#141D36` | 밤 하늘/안개 |

- **타이포그래피**: `NotoSansCJK-Regular.ttc` (Linux) → `NanumGothic.ttf` → `malgun.ttf` (Windows) → `AppleSDGothicNeo.ttc` (macOS) 순으로 자동 탐색 후 로드. 모두 실패 시 기본 폰트 폴백 + 콘솔 경고 로그 출력.
- **최소 텍스트 가독성**: `scale >= 0.58` (버튼 보조 라벨), 기본 HUD `scale >= 0.70`, 고대비 배경 패널 필수.

## 4. 화면별 레이아웃 및 버튼 정책 (CTAs)

### 4.1 타이틀 화면 (`TITLE`)
- 배경: 회전하는 대표 복셀 초원/강 풍경(또는 짙은 판타지 그라데이션)
- 중앙 카드: 게임 타이틀(`복셀 프론티어`), 부제, 버튼 2개
  - `시작하기` — 항상 활성 → `WORLD_SELECT` 전환 + 슬롯 목록 새로고침
  - `종료` — 항상 활성 → 애플리케이션 종료

### 4.2 월드 선택/생성 (`WORLD_SELECT`)
- 좌측: 저장된 월드 슬롯 목록(이름, 시드, 일차, 마지막 저장) + 각 행 `불러오기`, `삭제`
  - `불러오기` — 슬롯 존재 시 활성 → `SaveStore.load_world(slot_id)` (손상/검증 실패 시 토스트 안내) → `PLAYING`
  - `삭제` — 2단계 확인 클릭(`삭제 확인`) 후 `SaveStore.delete_world(slot_id)`
- 우측: 신규 월드 생성 폼(월드 이름 입력, 시드 입력 — 문자열 시드는 `deterministic_seed()`로 결정론적 변환, 빈칸이면 랜덤 정수)
  - `새 월드 생성` — 이름 비어 있지 않으면 활성 → `create_world` → `PLAYING`
  - `뒤로` — `TITLE` 전환

### 4.3 인게임 HUD (`PLAYING`, 1280×720 기준 상대 좌표)
- **좌상단**: 상태 바 카드 (`HP`, `스태미나`, `허기`, `Lv / XP` 게이지 및 수치) + 현재 장착 무기/방어구 요약
- **우상단**: 일차/시간 배지(`1일차 · 낮`), 바이옴 이름(`들판·강변`), 좌표 `(x, y, z)`, 미니맵(`M` 확장 토글, `Texture.apply()` 인플레이스 갱신 및 이동 시에만 지형 재샘플링)
- **상단 중앙**: 일시 토스트 알림(야간 습격 경보, 레벨업, 저장 완료, 제작 결과 — `2.6s` 페이드)
- **하단 중앙**:
  - 액티브 스킬 3슬롯 (`R` 회오리 / `V` 대지강타 / `C` 활력파동) — 쿨타임 오버레이 및 숫자 표시
  - 핫바 `1~9` 슬롯 — 아이템 이름 약어/색상 배지/수량, 선택 슬롯 `border_gold` 강조
  - 건축 모드 배지 (`TAB/B 건축 모드 ON · T 회전`)

### 4.4 인벤토리 및 제작 패널 (`INVENTORY`, `I` 토글)
- 좌측: 플레이어 `27`칸 백팩 + `9`칸 핫바 + `3`칸 장비(`무기`/`도구`/`갑옷`) — 장비 슬롯 버튼 클릭으로 백팩/핫바로 해제(`InventoryState.unequip`), 백팩 무기/도구/갑옷 클릭으로 장착/교체, `강화` 버튼으로 `+0~+5` 강화.
- 우측: 카테고리별 제작 목록(`전체`/`기초`/`시설`/`건축`/`제련·요리`/`장비`)
  - `제작` 버튼: 재료 충족 AND 스테이션 조건(`workbench`/`furnace`/`cooking_pot`/`alchemy_bench`) 충족 시 `accent_craft` 활성 → 클릭 시 `app.craft_recipe()` → `SimulationEngine.craft_item(recipe_id)` 호출 후 UI 즉시 갱신 & 토스트/`ui_click` SFX 재생.

### 4.5 보관함 패널 (`STORAGE`, 상자에 `F`)
- 좌측에 보관함 `18`슬롯(6×3), 우측에 플레이어 **백팩 `27`슬롯(9×3) + 핫바 `9`슬롯(9×1)**을 나란히 배치; 슬롯 클릭으로 상호 이동.

### 4.6 일시정지 (`PAUSED`, `Esc`)
- `계속하기` → `PLAYING`
- `지금 저장` → `save_world` + 토스트
- `음소거: ON/OFF` → `AudioPlayer.toggle_mute()`
- `타이틀로` → 자동 저장 후 `TITLE`

### 4.7 사망 화면 (`DEAD`, `hp <= 0`)
- 반투명 암적색 오버레이, 사망 안내("보유 자원의 35%가 묘비에 떨어졌습니다"), 묘비 좌표 표시
- `부활하기` — 항상 활성 → `SimulationEngine.respawn_player()` → `PLAYING`

## 5. 타격 피드백·모션·접근성 규칙
- **히트 스톱**: 일반 타격 `0.03s`, 2타 `0.035s`, 3타/스킬 `0.055s` (월드 엔티티 모션 일시 정지, UI 유지).
- **카메라 쉐이크**: `0.08s ~ 0.12s`, 감쇠 진폭 `[0.12, 0.25]`.
- **무기 스윙**: 캐릭터 전방 3D 피벗 아크 회전(`120°`) + 타격 스파크 복셀 파티클 `5~8`개.
- **몬스터 피격**: `0.10s` 백색/적색 발광 플래시 + 넉백 벡터 적용 + 플로팅 데미지 숫자 상승.
- **건축 고스트 프리뷰**: `build_mode == True`일 때 타겟 그리드에 반투명 블록/구조물 프리뷰(`녹색=설치 가능`, `적색=막힘/재료 부족`).
- **오류/실패 상태 처리**: 재료 부족/범위 초과/스테이션 없음/세이브 손상 등은 침묵하지 않고 상단 토스트로 한국어 안내 표시.

## 6. 데이터 연결 (Event → Render/UI 매핑)
| `GameEvent.kind` | payload | 렌더/UI/오디오 반응 |
|---|---|---|
| `block_broken` | `x,y,z,block_id` | 즉시 청크 리빌드, 파편 파티클, `mine` SFX |
| `block_placed` | `x,y,z,block_id/structure/crop/vehicle` | 즉시 청크/구조물 갱신, `place` SFX |
| `attack_swing` | `weapon_kind,combo_step,is_heavy` | 무기 스윙 애니메이션, `swing` SFX |
| `hit` | `pos,damage,is_crit,hit_stop,is_enemy` | 히트 플래시, 쉐이크, 히트 스톱, 숫자 팝업, `hit` SFX |
| `dash` | `pos,dir` | 대시 잔상 파티클, `dash` SFX |
| `skill_cast` | `skill_id,pos,radius` | 스킬 링/파동 파티클, `skill` SFX |
| `pickup` | `item_id,qty` | 토스트/핫바 강조, `pickup` SFX |
| `level_up` | `level` | 금빛 파티클/토스트, `levelup` SFX |
| `player_hurt` | `damage,pos` | 붉은 화면 비네팅 플래시, `hurt` SFX |
| `player_dead` | `gravestone_pos` | `DEAD` 모달 표시 |
| `raid_start` | `day,count` | 적색 습격 경보 토스트, `raid_horn` SFX |
| `turret_shot` | `origin,target` | 화살 투사체, `turret_shot` SFX |
| `door_toggle` | `x,y,z,is_open` | 문 열림/닫힘 상태 갱신, `ui_click` SFX |
| `toast` | `text` | 상단 중앙 알림 |
| `fishing_cast` / `fishing_bite` / `fishing_catch` | `pos,item_id` | 낚시 배지·물보라 파티클·`ui_click`/`pickup` SFX |
| `crop_harvest` | `x,y,z,qty` | 황금 파티클·`pickup` SFX |
| `trap_trigger` | `x,y,z,kind` | 타격 스파크·`hit` SFX |
| `boss_spawn` / `boss_aoe` / `boss_defeated` | `enemy_id,pos,radius` | 보스 HP 바·강렬한 파동 파티클·`raid_horn`/`levelup` SFX |
| `teleport` | `origin,target` | 보라색 수정 파티클·`skill` SFX |
| `vehicle_toggle` | `kind,mounted` | 탑승 배지 갱신·`ui_click` SFX |

> 참고: 제작 성공(`craft_recipe`)과 저장 완료(`manual_save`)는 `GameEvent` 큐를 거치지 않고 `app.py` 콜백에서 직접 `ActionResult`를 받아 토스트 및 `ui_click` SFX를 호출한다.

## 7. Phase 2~3 추가 UI/HUD 요소
- **상단 중앙 보스 HP 바**: 생존 중인 보스(`is_boss=True`)가 반경 `60`블록 내 있을 때 이름·페이즈(`P1`/`P2`)·HP 게이지 표시.
- **낚시 상태 배지**: 중앙 하단(스킬 바 위)에 `대기 중...` / `입질! (좌클릭/F)` 표시.
- **탑승 배지**: 광산 수레/나룻배 탑승 시 `광산 수레 탑승 중 (F 하차)` 또는 `나룻배 탑승 중 (F 하차)` 표시.
- **버프 배지**: 공격/이동 버프 활성 시 좌상단 상태 카드 하단에 남은 시간 표시.
- **웨이포인트 모달 (`WAYPOINT`)**: 활성화된 모든 석상 목록 버튼 제공, 클릭 시 즉시 이동 후 `PLAYING` 복귀.
- **제작 스테이션 표시**: 인벤토리/제작 패널에 `작업대`, `용광로`, `요리 솥`, `연금대` 근접 여부를 모두 표시.

## 8. Phase 4 UX 폴리시 & 탐험 가독성
- **인벤토리 카테고리 탭**: `전체` / `기초` / `시설` / `건축` / `제련·요리` / `장비` 버튼으로 레시피를 즉시 필터링.
- **장비 강화 바**: 인벤토리 상단 장비 슬롯(`무기` / `도구` / `갑옷`) 버튼(클릭 시 해제)과 현재 강화 수치(`+0~+5`), `강화` 버튼을 배치(`작업대`/`용광로` 근접 + 재료 충족 시 활성).
- **채굴 진행 게이지**: 블록 채굴 중 화면 하단 중앙(건축 배지 위)에 게이지와 진행률 표시.
- **몬스터 미니 HP 바**: 피해를 입은(`hp < max_hp`) 일반 몬스터 머리 위에 빨간 체력 바 표시.
- **미니맵 동적 마커**: 모닥불(주황), 웨이포인트(시안), 묘비(흰색), 보스(자홍), 적대 몬스터(적색), 플레이어(황금).
- **일시정지 음소거 토글**: `PAUSED` 모달에 `음소거 ON/OFF` 버튼 추가.
