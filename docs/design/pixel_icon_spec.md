# 복셀 프론티어 (`Voxel Frontier`) 자체 도트 픽셀아트 아이콘 규격서

> 문서 버전: `1.0` (기준 코드베이스: `v0.8.1`, 커밋 `ae9dd9c`) | 작성일: `2027-01-02` | 언어: 한국어 (`ko`)  
> 준수 기준: `SECURITY.md`, `docs/design/v0.8.0_expansion_spec.md`, `src/voxel_frontier/render/ui_theme.py`, `src/voxel_frontier/render/atlas.py`

---

## 1. 확정 규격 및 아틀라스 슬롯 예산

### 1.1 핵심 규격
- **원본 아이콘 해상도:** **`32×32 px`** RGBA (`nearest-neighbor` 정수배 확대 렌더링, `tex.filtering = None` + Panda3D `SamplerState.FT_nearest`)
  - `1920×1080` 기준 `camera.ui` 세로 `1.0 = 1080 px`이므로 핫바 `0.0593 ≈ 64 px`(2×), 소형 슬롯/탭 `0.0296 ≈ 32 px`(1×)에서 선명한 도트 에지를 유지한다.
- **정적 아틀라스:** `src/voxel_frontier/data/icons/atlas.png`
  - 크기: **`1024×512 px`** (`32열 × 16행 = 512슬롯`, RGBA PNG, 타임스탬프·가변 메타데이터 없음, `compress_level=9`)
  - 패킹 순서: `manifest.BATCH_NAMES` 배치 순서 → 배치 내 결정적 정렬 순서, **row-major**(`x = (idx % 32) * 32`, `y = (idx // 32) * 32`)
- **레지스트리:** `src/voxel_frontier/data/icons/registry.json` (`schema_version: 1`)
  ```json
  {
    "schema_version": 1,
    "atlas": "atlas.png",
    "atlas_sha256": "<64-hex lowercase>",
    "tile_size": 32,
    "atlas_width": 1024,
    "atlas_height": 512,
    "icons": {
      "item:wood_sword": { "x": 0, "y": 0, "w": 32, "h": 32, "sha256": "<64-hex>" },
      "craft_cat:smelt": { "x": 0, "y": 0, "w": 32, "h": 32, "sha256": "<64-hex>", "alias_of": "item:furnace" }
    }
  }
  ```
  - 초기 빈 상태(`"icons": {}`)에서는 `atlas.png` / `atlas_sha256` 없이 `validate_icon_registry()`가 `(0, [])`을 반환한다.
  - 비어 있지 않은 레지스트리는 `atlas_sha256`, PNG 말단 `IEND` 12바이트 트레일러, `PIL.Image.verify()`, RGBA 해상도, 타일별 크롭 SHA-256을 **fail-closed**로 검증한다.
- **독립 앱 실행 아이콘:** `packaging/icon.ico` (`16/32/48/256 px` RGBA PNG-in-ICO, `voxel_frontier.spec:21,73` 기존 훅이 자동 포함; 런타임 512슬롯 아틀라스 미포함)
- **의존성 제약:** 순수 Python + `Pillow`만 사용한다. `src/` 및 `tools/` 내 `numpy`, `eval`, `exec`, `pickle`, `marshal`, `shelve`, `runpy`, `__import__`, `importlib`, `shell=True`, Aseprite 외부 CLI 의존성은 **전면 금지**한다.

### 1.2 전체 슬롯 예산표 (Tier 1 + Tier 2 일괄 확정, Tier 3 제외)

| 구분 | 네임스페이스 / 산출물 | 고유 타일 | 별칭(`alias_of`) | 레지스트리 ID 합계 | 비고 |
|---|---|---:|---:|---:|---|
| Tier 1 | `item:*` — 무기 49 + 도구 12 + 방어구 31 + 보조 15 + 장신구 13 | 120 | 0 | 120 | Batch 1 (`equipment`) |
| Tier 1 | `slot:*` — 장비 빈 슬롯 각인 실루엣 | 7 | 0 | 7 | Batch 1 (`equipment`) |
| Tier 1 | `item:*` — 자원 84 + 블록 11 + 씨앗 6 | 101 | 0 | 101 | Batch 2 (`resources`) |
| Tier 1 | `item:*` — 음식/작물/어종 55 + 물약/비약/코팅/두루마리 32 + 기타 소비 24 | 111 | 0 | 111 | Batch 3 (`consumables`) |
| Tier 1 | `item:*` — 건축/시설/포탑/함정 40 + 소환 3 + 트로피 3 + 탈것 2 | 48 | 0 | 48 | Batch 4 (`world_items`, `STRUCTURES` 1:1 공유) |
| Tier 1 | `skill:*` — 액티브 스킬 | 15 | 0 | 15 | Batch 5 (`skills_status`) |
| Tier 1 | `status:*` — 상태이상/버프 | 9 | 0 | 9 | Batch 5 (`skills_status`) |
| Tier 1 | `packaging/icon.ico` — 앱 실행 아이콘 | (독립 파일) | 0 | (미포함) | Batch 6 `render_app_icon()` |
| **Tier 1 소계** | **아틀라스 411슬롯 + 독립 ICO 1종** | **411** | **0** | **411** | |
| Tier 2 | `craft_cat:*` — 제작 카테고리 탭 11종 | 4 | 7 | 11 | 신규: `all`, `basic`, `station`, `build` / 별칭: 제작대 7종→`item:<station>` |
| Tier 2 | `filter:*` — 가방/상점 필터 탭 4종 | 3 | 1 | 4 | 신규: `gear`, `resource`, `consumable` / 별칭: `filter:all`→`craft_cat:all` |
| Tier 2 | `milestone:*` — 개척 마일스톤 전용 배지 | 8 | 0 | 8 | Batch 6 (`ui_tier2`) |
| Tier 2 | `set:*` — 장비 세트 효과 엠블럼 | 10 | 0 | 10 | Batch 6 (`ui_tier2`) |
| Tier 2 | `ui:*` — HUD/시스템 공통 아이콘 | 29 | 0 | 29 | 코어 22 + 음소거/해제/저장/강화/스킬/구매/판매 7 |
| **Tier 2 소계** | **신규 54슬롯 + 별칭 8종** | **54** | **8** | **62** | |
| **총계** | **Tier 1 + Tier 2 통합** | **465** | **8** | **473** | **여유 47슬롯** (`465 / 512 = 90.8%`) |

- **Tier 3 제외:** 미니맵 마커(~14), 바이옴 엠블럼(4), NPC 초상화(5), 몬스터/보스 도감 초상화(40)는 512슬롯을 초과(`473 + 63 = 536 > 512`)하므로 기본 범위에서 제외한다. 추후 별도 요청 시 전용 2번 아틀라스 또는 `1024×1024` 확장을 검토한다.

---

## 2. 네임스페이스 아이콘 ID 규약

모든 레지스트리 키는 정규식 `\A[a-z0-9_]+:[a-z0-9_]+\Z`를 엄격히 준수한다. 접두사 네임스페이스로 `ITEMS`↔`STRUCTURES`(40건) 및 `craft_cat`↔`filter`(`all`, `gear` 2건) 충돌을 원천 차단한다.

| 네임스페이스 | 소스 / 정의 위치 | 예시 | `icon_loader` 헬퍼 |
|---|---|---|---|
| `item:<item_id>` | `catalog.ITEMS` (380종, `STRUCTURES` 40종 1:1 재사용) | `item:wood_sword`, `item:furnace` | `item_icon_id(id)` |
| `skill:<skill_id>` | `catalog.SKILLS` (15종) | `skill:whirlwind`, `skill:frost_nova` | `skill_icon_id(id)` |
| `status:<status_id>` | `catalog.STATUS_EFFECTS` (9종, `StatusEffectId.value`) | `status:bleed`, `status:haste` | `status_icon_id(id)` |
| `slot:<slot_id>` | `core.types.EQUIP_SLOTS` (7종) | `slot:weapon`, `slot:accessory` | `slot_icon_id(id)` |
| `craft_cat:<cat_id>` | `hud.py:_CRAFT_CATEGORIES` (11종, 7종은 `alias_of`) | `craft_cat:all`, `craft_cat:smelt` | `craft_cat_icon_id(id)` |
| `filter:<cat_id>` | `hud.py:_ITEM_FILTER_CATEGORIES` (4종, `all`은 `alias_of`) | `filter:gear`, `filter:consumable` | `filter_icon_id(id)` |
| `milestone:<ms_id>` | `catalog.MILESTONES` (8종 전용 배지) | `milestone:first_timber` | `milestone_icon_id(id)` |
| `set:<set_id>` | `catalog.SET_BONUSES` (10종) | `set:frost_beast`, `set:aether` | `set_icon_id(id)` |
| `ui:<ui_id>` | `manifest.UI_ICON_IDS` (29종) | `ui:hp`, `ui:phase_night`, `ui:save` | `ui_icon_id(id)` |

**별칭(`alias_of`) 규칙:**
- 제작대 7종: `craft_cat:gear`→`item:workbench`, `craft_cat:smelt`→`item:furnace`, `craft_cat:cook`→`item:cooking_pot`, `craft_cat:alchemy`→`item:alchemy_bench`, `craft_cat:smithy`→`item:smithy_anvil`, `craft_cat:loom`→`item:loom_tannery`, `craft_cat:rune`→`item:rune_altar`.
- 필터 전체 탭: `filter:all`→`craft_cat:all`.
- 자기 자신 참조, 다단계 체인 별칭, 대상 좌표/SHA 불일치는 `--check` 및 `icon_loader.py`에서 모두 거부한다.

---

## 3. 도트 픽셀아트 스타일 가이드

### 3.1 배경 대비 및 외곽선 규칙
게임 UI 배경 토큰(`render/ui_theme.py`)은 모두 짙은 네이비-슬레이트 톤이다.

| UI 토큰 | Hex | 용도 |
|---|---|---|
| `BG_PANEL_DARK` | `#0E131D` | 핫바 슬롯 내부, 짙은 패널 |
| `SLOT_BG` | `#182132` | 빈 장비 슬롯, 콘택트 시트 검수 배경 |
| `BG_TOOLTIP` | `#0B1220` | 아이템/스킬 상세 툴팁 박스 |
| `BORDER_PANEL` | `#5C6F91` | 기본 테두리 |
| `BORDER_GOLD` | `#E6B84C` | 선택/강조 테두리 |

- **1px 재질 톤 딥 외곽선 (순수 `#000000` 금지):**
  - `palette.apply_outline(img, ramp.outline)`(4-이웃 기본)을 사용해 실루엣 바깥에 1px 외곽선을 둘러 `#0E131D`/`#182132` 위에서 배경과 자연스럽게 분리하면서도 또렷한 경계를 유지한다.
  - 순수 검정은 네이비 배경에 묻히므로 반드시 재질 색상에 **약 30~40% 명도 + 청자색 편이(hue-shift)**를 준 딥 컬러를 사용한다.
- **어두운 재질 림 하이라이트 및 대비 기준(vs `SLOT_BG #182132`):**
  - 일반 재질은 내부 `base` 명암(`CR >= 2.0`, 예: `steel_dark` `base=#64748B`, `luma=114.3`, `CR 3.39` — 저휘도 대상 아님)과 `light`/`spec` 하이라이트로 배경과 분리한다.
  - 저휘도 재질(`base luma < 65`: `obsidian` `CR 1.37`, `shadow` `1.39`, `shadow_silk` `1.47`, `void` `1.79` 및 `coal` `dark luma=45.3` / `base CR 1.64`)은 `outline`을 `dark`보다 밝은 슬레이트/보라 톤으로 올리고(예: `obsidian` `#4A3468` `CR 1.52`, `shadow_silk` `#4A3578` `CR 1.59`), `apply_shading_pass(..., rim_color=ramp.spec)` 또는 좌상단 1px 밝은 림 픽셀을 추가해 `light`/`spec`(`CR 2.27~3.61+` / `spec > 5.7`)으로 `#182132`·`#0E131D` 위에서 실루엣이 즉각 읽히게 한다.

### 3.2 광원 · 명암 램프 · 여백
- **광원 방향:** 전역 **`(-1, -1)` 좌상단 45° 광원** 통일.
  - 좌상단 모서리/상면 = `spec` / `light`, 중앙 면 = `base`, 우하단/하면 = `dark`, 1px 외곽 = `outline`.
- **5단계 명암 구조:** 모든 재질은 `(outline, dark, base, light, spec)` 5단계 `MaterialRamp`로 구성한다.
- **단색 사각형·임시 플레이스홀더 금지:** `--check`는 완전 투명 타일 및 가시 RGBA 색상 **3색 미만** 퇴화 타일을 즉시 실패 처리한다.
- **캔버스 안전 여백:** `32×32` 기준 외곽 1~2px 여백을 유지(`2×2`~`29×29` 핵심 영역)해 슬롯 테두리나 코너 수량 배지(`1~9`, `x99`)와 겹치지 않도록 한다.

### 3.3 카테고리별 실루엣 및 구도 기준

| 카테고리 | 권장 구도 / 시야각 | 핵심 시각 요소 |
|---|---|---|
| 검 / 대검 / 단검 / 도끼 / 곡괭이 / 괭이 / 낚싯대 | **좌하단(손잡이) → 우상단(날/끝) 45° 대각선** | 티어별 가드·홈·날 두께 차별화, 대검은 폭 2~3px 확장 + 풀러, 단검은 콤팩트하고 날카로운 끝 |
| 활 (`weapon_bow`) | 대각선 곡선(현이 우하단) | 목재/금속 활몸 + 팽팽한 활시위 + 상위 티어 원소 화살촉 장식 |
| 지팡이 (`weapon_staff`) | 좌하단→우상단 대각선 | 장식 헤드(보석/오브/룬/용머리) + 발광 코어 |
| 투구 / 갑옷 / 장화 / 방패 | **정면 0° 좌우 대칭**(장화는 약간 우측 3/4) | `mirror_x(fold_left_to_right=True)` 활용, 갑옷은 어깨 견갑·흉갑 릿지로 티어 구분 |
| 화살통 / 마도서 / 망토 | 3/4 정면 사선 | 화살통 깃털 다발, 마도서 표지 문양·잠금장식, 망토 주름·깃 |
| 장신구 (반지/부적/목걸이/인장) | 정면 대칭 또는 약간 3/4 | 보석 컷(`overlay_gem`), 금속 체인/고리 |
| 빈 장비 슬롯 (`slot:*`) | 해당 장비와 동일 구도 | `draw_slot_silhouette()` 저채도 각인 스타일 (`#384862`~`#93A7C4`) |
| 블록 아이템 (`item:*`, `place_block_id`) | **미니 아이소메트릭 큐브** | `draw_iso_cube()` + `render/atlas.py` `base_color`·`emissive`·질감 직접 연계 |
| 광석 / 주괴 / 보석 / 목재 / 약초 / 가죽 / 천 | 정면 또는 3/4 사선 | 원석은 암반+광맥 점박이, 주괴는 사다리꼴 벽돌 베벨, 약초는 잎·꽃·버섯 고유 실루엣 |
| 음식 / 작물 / 어종 | 정면·수평 사선(생선 좌상→우하) | 김/광택/접시/그릇 구분으로 원재료 vs 요리 즉시 식별 |
| 물약 / 비약 / 기름 / 두루마리 | 정면 병형(등급별 병 모양 차별화) | 하급=원형 플라스크, 상급=넓은 각병/장식마개, 기름=갈색/기울어진 병, 두루마리=말린 양피지+리본 |
| 건축 / 시설 / 포탑 / 함정 / 탈것 | 아이소메트릭 2.5D 소품 | 제작대 7종은 `craft_cat:*` 탭에서도 선명히 식별되도록 대형 실루엣 사용 |
| 소환 아이템 (`summon`, 3종) | 정면 대칭 오브/토템/제단 인장 | 중앙 발광 코어 + 공명 고리/파편으로 보스·소환 의식 상징 |
| 트로피 (`trophy`, 3종) | 정면 대칭 목재/금속 방패 받침 | 보스 특징(뿔/왕관/핵 등) 실루엣 + 하단 명판으로 전리품 구분 |
| 제작 탭 (`craft_cat:*`, 비별칭 4종: `all`, `basic`, `station`, `build`) | 정면 중앙 고대비 엠블럼 | 3×3 격자(`all`), 도구 교차(`basic`), 작업대 실루엣(`station`), 망치+벽돌(`build`) |
| 필터 탭 (`filter:*`, 비별칭 3종: `gear`, `resource`, `consumable`) | 정면 중앙 단순 실루엣 | 검+방패(`gear`), 광석/통나무(`resource`), 물약병(`consumable`) (`filter:all`은 `craft_cat:all` 별칭) |
| 스킬 (`skill:*`) | `draw_emblem_frame()` 정사각 베벨 프레임 | 근접=강철/적금, 원거리=에메랄드/청동, 마법=보라/시안 테두리 + 역동적 궤적 |
| 상태이상 / 버프 (`status:*`) | 프레임 없는 고대비 심볼 (또는 얇은 림) | 버프(`shield`, `haste`)는 밝은 시안/금색 상향 실루엣, 디버프 7종은 강한 색 분리 |
| 마일스톤 / 세트 효과 | `shield` / `hex` / `round` / `badge` 프레임 | 금/은/재질 베벨 테두리 + 중앙 상징 문양 (`set:frost_beast`는 `frost_iron`+`ice`+`bone` 조합) |
| HUD 공통 (`ui:*`) | 간결한 1px 윤곽 단일 심볼 | `16~24px` 축소 시에도 뭉개지지 않는 굵은 획 |

### 3.4 원소 · 룬 · 보석 오버레이 (`palette.py`)
- `overlay_gem(img, cx, cy, ramp, radius=2)`: 무기 가드/지팡이 헤드/반지/마도서에 컷팅 보석 + 반사광 합성.
- `overlay_element(img, element)`:
  - `fire`: 우상단 주황-노랑 불꽃 혀와 불티
  - `frost` / `ice`: 밝은 시안 4방 서리 결정체
  - `poison`: 연두-에메랄드 독방울 및 기포
  - `lightning`: 지그재그 황백 번개 아크
  - `bleed`: 진홍색 대각선 출혈 방울
  - `rune`: 파란색 빛나는 룬 각인 획
  - `aether`: 보라-라벤더 별빛 마력 입자
  - `holy`: 황금 십자 성광 스파클
  - `shadow` / `void`: 짙은 남보라 암영 기운 입자
  - `nature`: 생동감 있는 연두 잎사귀 장식

---

## 4. 전체 재질·원소 5단계 컬러 램프 테이블 (`tools/icon_art/palette.py`)

모든 값은 `tools/icon_art/palette.py`의 `RAMPS` 딕셔너리와 100% 동일하다.

### 4.1 목재 계열
| 키 | Outline | Dark | Base | Light | Spec |
|---|---|---|---|---|---|
| `wood` | `#362018` | `#6B4128` | `#A47148` | `#C89F74` | `#E6C7A2` |
| `pine` | `#2C1C14` | `#4E3422` | `#6E4C2E` | `#966B44` | `#BE9468` |
| `frost_wood` | `#2A3B4F` | `#506E8A` | `#88AAC2` | `#B8D6E8` | `#E4F4FC` |
| `crystal_wood` | `#2E2656` | `#504696` | `#7E76E0` | `#ADA8F8` | `#E2E0FF` |
| `planks` | `#382316` | `#765130` | `#B2804C` | `#D1A675` | `#EBD0AA` |
| `planks_dark` | `#2F1E14` | `#64442A` | `#9E7244` | `#BC9162` | `#DCBA8E` |
| `treant_wood` | `#182B1E` | `#2D4F2E` | `#4A6E36` | `#709648` | `#A2C46C` |

### 4.2 지형 · 광물 · 자연
| 키 | Outline | Dark | Base | Light | Spec |
|---|---|---|---|---|---|
| `stone` | `#28303E` | `#5A6474` | `#848B96` | `#ADB6C4` | `#DCE3EC` |
| `slate` | `#1E2236` | `#353A54` | `#4A4C62` | `#6B728E` | `#9AA3BE` |
| `dirt` | `#301E16` | `#5E3F28` | `#8A603E` | `#B28258` | `#D4AC82` |
| `sand` | `#524228` | `#A69058` | `#DEC88A` | `#EFE0B0` | `#FAF2D4` |
| `snow` | `#465D78` | `#94B2CE` | `#D4E4F2` | `#ECF4FC` | `#FFFFFF` |
| `water` | `#163252` | `#2068A4` | `#3098D6` | `#68C4F2` | `#B8ECFF` |
| `grass` | `#1A3820` | `#387836` | `#60B24C` | `#8CD468` | `#C8F0A2` |
| `leaves` | `#142C1E` | `#245E30` | `#388A3E` | `#5CB854` | `#98E080` |
| `coal` | `#343E54` | `#262E3C` | `#3A4456` | `#5B6880` | `#8B9BB6` |
| `sulfur` | `#403614` | `#8F821C` | `#CCC23E` | `#EAE06E` | `#FBF6AE` |
| `glass` | `#2C4E6A` | `#68A8CC` | `#BAE6FD` | `#E0F4FF` | `#FFFFFF` |

### 4.3 금속 계열
| 키 | Outline | Dark | Base | Light | Spec |
|---|---|---|---|---|---|
| `copper` | `#3C1E18` | `#8A4426` | `#D97742` | `#F0A268` | `#FCD4A8` |
| `tin` | `#2E3844` | `#707E88` | `#B2BEC6` | `#D2DCE2` | `#EEF4F8` |
| `bronze` | `#3A2414` | `#84501E` | `#CD7F32` | `#E6A85E` | `#F8D8A0` |
| `iron` | `#2C3648` | `#687484` | `#9CA3AF` | `#CBD5E1` | `#F1F5F9` |
| `steel_dark` | `#263044` | `#3F4B5E` | `#64748B` | `#94A3B8` | `#CBD5E1` |
| `silver` | `#364258` | `#8A98AE` | `#C8D4E4` | `#E2E8F0` | `#FFFFFF` |
| `gold` | `#4A2E10` | `#A66E14` | `#F5B820` | `#FACC15` | `#FEF08A` |
| `ancient_gold` | `#442812` | `#9A6218` | `#E6A828` | `#F4C844` | `#FFF09E` |
| `frost_iron` | `#1E3E5C` | `#3B82B8` | `#7DD3FC` | `#BAE6FD` | `#F0F9FF` |
| `obsidian` | `#4A3468` | `#2B1942` | `#48266E` | `#7C3AED` | `#C4B5FD` |

### 4.4 보석 · 마력 계열
| 키 | Outline | Dark | Base | Light | Spec |
|---|---|---|---|---|---|
| `amber` | `#44220E` | `#A6560A` | `#F59E0B` | `#FBBF24` | `#FEF08A` |
| `crystal` | `#1A3A5C` | `#1CA6C8` | `#38E0F0` | `#8CF0FA` | `#E4FCFF` |
| `rune` | `#1C2C5E` | `#3B62C4` | `#60A5FA` | `#93C5FD` | `#E0F2FE` |
| `aether` | `#34185A` | `#6D34B8` | `#A855F7` | `#C084FC` | `#F3E8FF` |
| `void` | `#3B1C66` | `#2E1065` | `#5B21B6` | `#7C3AED` | `#C4B5FD` |
| `ruby` | `#421222` | `#991B2C` | `#E11D48` | `#FB7185` | `#FFE4E6` |
| `emerald` | `#103A24` | `#047857` | `#10B981` | `#4ADE80` | `#BBF7D0` |
| `sapphire` | `#16285A` | `#1D4ED8` | `#3B82F6` | `#60A5FA` | `#DBEAFE` |
| `amethyst` | `#361A54` | `#6D28D9` | `#8B5CF6` | `#A78BFA` | `#EDE9FE` |
| `copper_red` | `#421A14` | `#9A3412` | `#C86D3B` | `#EA8A52` | `#FCD0AE` |

### 4.5 유기 · 가죽 · 천 · 음식 · 전리품
| 키 | Outline | Dark | Base | Light | Spec |
|---|---|---|---|---|---|
| `leather` | `#301A10` | `#642C0E` | `#92400E` | `#B46428` | `#DA9252` |
| `hunter` | `#1A2812` | `#2C4214` | `#3F6212` | `#65A30D` | `#A3E635` |
| `cloth` | `#384254` | `#8A94A6` | `#CBD5E1` | `#E5E7EB` | `#F8FAFC` |
| `silk` | `#364258` | `#94A3B8` | `#E2E8F0` | `#F1F5F9` | `#FFFFFF` |
| `shadow_silk` | `#4A3578` | `#2A1F4E` | `#4C1D95` | `#6D28D9` | `#A78BFA` |
| `bone` | `#443A2E` | `#9C8E74` | `#D8CCA8` | `#F1EAD2` | `#FFFDF2` |
| `herb` | `#14341C` | `#1C7A3A` | `#22C55E` | `#6EE7B7` | `#D1FAE5` |
| `parchment` | `#4A341C` | `#A88444` | `#E6C884` | `#FDE68A` | `#FEF9C3` |
| `blood` | `#3A0E14` | `#7F1D1D` | `#B91C1C` | `#DC2626` | `#F87171` |
| `meat` | `#46181A` | `#9E2A32` | `#DC4C54` | `#F87171` | `#FECACA` |
| `cooked_meat` | `#36160C` | `#7C2D12` | `#C2410C` | `#EA580C` | `#FDBA74` |
| `bread` | `#462810` | `#9A5B14` | `#D97706` | `#F59E0B` | `#FDE68A` |
| `berry` | `#420C22` | `#9F1239` | `#E11D48` | `#FB7185` | `#FECDD3` |
| `slime` | `#143822` | `#16A34A` | `#4ADE80` | `#86EFAC` | `#DCFCE7` |

### 4.6 원소 · 상태이상 · HUD 스탯 · UI 프레임
| 키 | Outline | Dark | Base | Light | Spec |
|---|---|---|---|---|---|
| `fire` | `#4A160C` | `#B91C1C` | `#EA580C` | `#F97316` | `#FEF08A` |
| `ice` | `#1C3B5C` | `#0284C7` | `#38BDF8` | `#7DD3FC` | `#E0F2FE` |
| `poison` | `#163414` | `#15803D` | `#22C55E` | `#84CC16` | `#D9F99D` |
| `lightning` | `#3E3212` | `#CA8A04` | `#FACC15` | `#FEF08A` | `#FFFFFF` |
| `bleed` | `#380B14` | `#881337` | `#DC2626` | `#FB7185` | `#FFE4E6` |
| `holy` | `#4A3A18` | `#B48A20` | `#FACC15` | `#FEF08A` | `#FFFFFF` |
| `arcane` | `#2A1858` | `#5B21B6` | `#8B5CF6` | `#C4B5FD` | `#F5F3FF` |
| `shadow` | `#2D2248` | `#221E3A` | `#3B335C` | `#6366F1` | `#A5B4FC` |
| `heal` | `#421222` | `#9F1239` | `#E04F5F` | `#FB7185` | `#FFE4E6` |
| `stamina` | `#0C3A2C` | `#0F766E` | `#39C07F` | `#6EE7B7` | `#D1FAE5` |
| `hunger` | `#46240E` | `#B45309` | `#E69F35` | `#FBBF24` | `#FEF08A` |
| `xp` | `#162E5A` | `#1D68C4` | `#4DA6FF` | `#93C5FD` | `#E0F2FE` |
| `ui_slate` | `#243044` | `#3B4A66` | `#5C6F91` | `#8CA0C2` | `#CBD5E1` |
| `ui_gold` | `#442C12` | `#9A6E1C` | `#E6B84C` | `#FACC15` | `#FEF08A` |
| `ui_metal` | `#263042` | `#4E5C74` | `#7C8AA2` | `#B0BDD0` | `#E2E8F0` |
| `ui_wood` | `#321E14` | `#623E24` | `#92623A` | `#BA8858` | `#DFBA90` |
| `ui_danger` | `#3E121A` | `#7F1D1D` | `#C93B4A` | `#F43F5E` | `#FDA4AF` |
| `ui_safe` | `#0A3628` | `#065F46` | `#34D399` | `#6EE7B7` | `#D1FAE5` |
| `ui_info` | `#14344E` | `#0369A1` | `#38BDF8` | `#7DD3FC` | `#E0F2FE` |
| `ui_purple` | `#2E184E` | `#6B21A8` | `#A855F7` | `#C084FC` | `#F3E8FF` |
| `slot_silhouette` | `#28354C` | `#384862` | `#4F6280` | `#6E83A4` | `#93A7C4` |

> 신규 특수 색상이 필요할 때는 `palette.make_ramp_from_hex(base_hex)`를 사용해 색상 편이 5단계 램프를 일관되게 파생한다.

---

## 5. 모듈 아키텍처 및 CLI 워크플로

### 5.1 파일 구조
```text
tools/
├── generate_icons.py          # CLI (--build, --only, --check, --preview, --self-test-pipeline)
└── icon_art/
    ├── __init__.py            # 상수 메타데이터 (TILE_SIZE=32, ATLAS=1024x512)
    ├── palette.py             # 5단계 MaterialRamp + 32x32 드로잉/명암/외곽선/아이소/오버레이 프리미티브
    ├── manifest.py            # 실시간 카탈로그 기반 465 고유 + 8 alias 매니페스트 & hud.py AST 검증
    ├── equipment.py           # Batch 1: 장비 120 + 빈 슬롯 7 = 127
    ├── resources.py           # Batch 2: 자원 84 + 블록 11 + 씨앗 6 = 101
    ├── consumables.py         # Batch 3: 음식 55 + 물약 32 + 기타 소비 24 = 111
    ├── world_items.py         # Batch 4: 구조물 40 + 소환/트로피/탈것 8 = 48
    ├── skills_status.py       # Batch 5: 액티브 스킬 15 + 상태이상/버프 9 = 24
    └── ui_tier2.py            # Batch 6: 탭/필터/마일스톤/세트/UI 54 + render_app_icon()

src/voxel_frontier/
├── data/icons/
│   ├── atlas.png              # 1024×512 RGBA 결정적 아틀라스 (빌드 산출물)
│   └── registry.json          # schema_version: 1 메타데이터 & SHA-256
└── render/
    └── icon_loader.py         # 보안 검증·캐싱·lazy engine import·HUD 헬퍼

packaging/
└── icon.ico                   # 16/32/48/256px 다중 해상도 앱 아이콘 (빌드 산출물)

docs/design/
├── pixel_icon_spec.md         # 본 규격서
└── icon_previews/*.png        # 콘택트 시트 검수 이미지 (1× 실제 + 4× NN 확대)
```

### 5.2 배치 개발 및 검수 워크플로
```bash
# 1) 파이프라인 자체 합성 점검 (레포 데이터 무변경, 임시 디렉터리 격리)
python3 tools/generate_icons.py --self-test-pipeline

# 2) 배치 단위 작업 및 콘택트 시트 검수 (공유 atlas/registry/ico 건드리지 않음)
python3 tools/generate_icons.py --only equipment --check --preview
python3 tools/generate_icons.py --only resources --check --preview
python3 tools/generate_icons.py --only consumables --check --preview
python3 tools/generate_icons.py --only world_items --check --preview
python3 tools/generate_icons.py --only skills_status --check --preview
python3 tools/generate_icons.py --only ui_tier2 --check --preview

# 3) 전 배치 완료 후 통합 빌드 + 전수 무결성/결정성 검증 + 전체 프리뷰 출력
python3 tools/generate_icons.py --build --check --preview
```

- `--only <batch>`는 해당 배치 모듈만 정적으로 임포트하며 공유 산출물(`atlas.png`, `registry.json`, `packaging/icon.ico`)을 절대 수정하지 않는다.
- `--check`는 ① 누락·고아 ID 0건, ② 투명 타일·`< 3`색 퇴화 타일 0건, ③ 타일 경계/정렬/중복 좌표 0건(`alias_of` 예외), ④ `atlas_sha256` 및 타일별 크롭 SHA-256 일치, ⑤ `hud.py` AST 상수(`_CRAFT_CATEGORIES`, `_ITEM_FILTER_CATEGORIES`, `_EQ_KEYS`+`_EQ_EXTRA_KEYS`) 정합성, ⑥ **재렌더링 바이트 단위 결정성**을 전수 확인한다.
- `--preview`는 각 아이콘을 `SLOT_BG(#182132)` 위 **`1×(32×32)` + `4×(128×128 nearest-neighbor)`**와 ID 라벨로 구성한 콘택트 시트(`docs/design/icon_previews/<batch>.png` 및 전체 `atlas_overview.png`)를 원자적으로 기록한다.
