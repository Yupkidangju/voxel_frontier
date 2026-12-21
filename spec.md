# 복셀 프론티어 (Voxel Frontier) — 마스터 명세서 (`spec.md`)

> 문서 버전: `0.4.0` | 작성일: `2026-12-21` | 언어: 한국어 (`ko`)  
> 준수 기준: `GHack/AGENTS.md` (D3D Protocol v1.4), `GHack/AI_IMPLEMENTATION_DOC_STANDARD.md`  
> 표기 규칙: 사용자 인터뷰로 확정된 항목은 **확정**, 에이전트가 보완한 기본값은 **[Assumption]** 으로 표기합니다.

---

## 1. 문서 운영 규칙
- 본 문서는 제품 목표, 범위, 계약(타입·데이터·수식·상태 전이), 검증 기준의 단일 기준(Source of Truth)입니다.
- 코드 변경으로 계약이나 로드맵이 달라지면 동일 작업 단위 내에서 본 문서와 `designs.md`, `DESIGN_DECISIONS.md`, `CHANGELOG.md`를 함께 갱신합니다.
- 모든 코어 게임 로직(`core/`, `world/`, `game/`, `data/`, `audio/`)은 렌더링 엔진(`ursina`, `panda3d`)을 import 하지 않아야 합니다.

## 2. 프로젝트 식별 정보
- **프로젝트명 [Assumption]**: 복셀 프론티어 (`Voxel Frontier`)
- **패키지 경로**: `src/voxel_frontier`
- **버전**: `0.4.0` (Phase 1~4 구현 완료 및 Turn 1 감사 수정 반영)
- **런타임**: Python `3.11+` (검증 환경: `3.12.16`)
- **플랫폼**: 데스크톱 (Windows / macOS / Linux; 원격 Linux 검증은 `xvfb-run` 오프스크린 포함)
- **기본 언어**: 한국어 (`ko`), 문자열 테이블 분리(`data/i18n/ko.json`)로 다국어 확장 가능

## 3. 목표 및 성공 기준

### 3.1 최종 목표 (전체 비전)
Ursina(Panda3D) 기반 2.5D 쿼터뷰 직교 카메라와 진짜 3D 복셀 청크 메시를 이용해, 무한 절차적 월드(들판·강·숲·바위/설산·고대 수정지대)를 탐험하며 블록 채굴·건축·제작·핵&슬래시 전투·낮/밤 거점 습격·바이옴 보스 토벌·농사·요리·낚시·함정·수송 장치까지 즐기는 싱글플레이 생존 액션 게임.

### 3.2 Phase 1~4 핵심 성공 기준
1. **무한 청크 월드**: 시드 기반으로 산·들·강·숲·설산·수정지대 4대 바이옴이 생성되고, 이동에 따라 청크(`16×16×48`)가 동적 로드/언로드되며 노출면 컬링 + 코너 AO 메시가 렌더링된다. 신규 청크 로드 시 인접 청크 경계면도 재컬링된다.
2. **블록 지형 변형 & 건축**: 마우스 직교 레이캐스트로 지형 블록·구조물·작물·(나룻배/낚싯대 시) 수면을 정확히 피킹해 채굴/철거/배치(`Tab`/`B` 고스트 프리뷰)할 수 있다. 보관함 철거 시 내부 아이템은 모두 드랍된다.
3. **쿼터뷰 직교 카메라**: `Orthographic` 카메라가 플레이어를 추적하며 `Q`/`E` 90도 단위 회전 및 마우스 휠 줌(`[12.0, 38.0]`)이 작동한다.
4. **핵&슬래시 전투 & 성장**: 검·도끼·활·지팡이 4종 무기 + 곡괭이, 3타 콤보, 무적 대시(`Shift`), 액티브 스킬 3종(`R`/`V`/`C`), 레벨업 스탯 성장, 몬스터 5종 AI + 보스 3종(2페이즈), 낮/밤 주기 및 밤 습격 웨이브, 방어 포탑(`arrow_turret`) 자동 사격이 동작한다.
5. **제작·생존·사망/부활**: `I` 인벤토리/제작 패널(카테고리 필터·장비 장착/해제·`+0~+5` 강화)과 `STORAGE` 패널(상자 18칸 + 백팩 27칸 + 핫바 9칸)을 제공하며, HP/스태미나/허기 및 소프트코어 묘비 드랍·모닥불 부활이 작동한다.
6. **멀티 슬롯 델타 저장 (`v3`)**: 월드 생성(이름·결정론적 시드)·불러오기·자동 저장(`60s`)·수동 저장(`F5`)이 원자적 파일 교체(`*.tmp → os.replace`), 심볼릭 링크 차단, 손상/변조 데이터 안전 검증과 함께 동작한다.
7. **절차적 오디오 & 한국어 UI**: 순수 파이썬 합성 효과음/앰비언트 BGM과 한국어 UI(외부 문자열 테이블 `ko.json`, 음소거 토글)가 연동된다.
8. **자동 검증**: 헤드리스 `pytest` 테스트(회귀 테스트 포함) 전량 통과, `xvfb-run` 오프스크린 스모크 실행 종료 코드 `0`, 휠 패키징 검증.

## 4. 비목표 (Non-Goals)
- 멀티플레이 / LAN 협동 / 원격 서버 연동 (싱글플레이 전용)
- 전기 회로(레드스톤식 논리 게이트)·컨베이어 자동 분류 시스템
- 갈증 및 바이옴 체온 기반 하드코어 생존 페널티
- 외부 상용 3D 모델/음원 에셋 다운로드 의존성 (모든 텍스처·메시·음원은 코드로 절차적 생성)

## 5. 확정 핵심 결정 (Frozen Decisions)

| 영역 | 결정 내용 | 출처 |
|---|---|---|
| 렌더링 엔진 | Ursina (Panda3D 기반), 3D 복셀 메시 + 조명 | 인터뷰 확정 |
| 카메라 | 쿼터뷰 직교(Orthographic) + `Q`/`E` 90° 스냅 회전 + 휠 줌 | 인터뷰 확정 |
| 월드 구조 | 청크 기반 무한 절차적 월드 (`16×16×48`, 시드 기반) | 인터뷰 확정 |
| 지형 변형 | 모든 지형 블록 자유 채굴/설치 + 구조물 배치 병행 | 인터뷰 확정 |
| 핵심 루프 | 탐험·채집·건축 + 낮/밤 거점 습격 + 바이옴 보스 토벌 | 인터뷰 확정 |
| 전투/성장 | 무기 교체(검/도끼/활/지팡이) + 3타 콤보 + 무적 대시 + 스킬 3종 + 레벨업 | 인터뷰 확정 |
| 조작 전환 | 1~9 핫바 + `Tab`/`B` 건축 고스트 프리뷰 ON/OFF + `Space` 점프 / `Shift` 대시 / `F` 상호작용 | 인터뷰 확정 |
| 생존 스탯 | `HP` + `Stamina` + `Hunger` (갈증·체온 제외) | 인터뷰 확정 |
| 아트/조명 | 선명한 판타지 복셀, 낮→노을→푸른 밤 + 횃불/모닥불 광원 | 인터뷰 확정 |
| 바이옴/보스 | 4대 바이옴(`meadow_river`, `forest`, `rock_snow_mountain`, `ancient_crystal`) + 보스 3종 | 인터뷰 확정 |
| 확장 콘텐츠 | 농사·요리·낚시·레일/광산 수레·나룻배·웨이포인트·가시/감속 함정·포탑·유적 랜드마크·장비 강화 | 인터뷰 확정 |
| 저장 방식 | 싱글플레이 + 다중 월드 슬롯(이름·시드) 로컬 델타 JSON 저장 (`schema_version: 3`) | 인터뷰 확정 |
| 언어/오디오 | 한국어 기본 UI(`i18n/ko.json`) + 코드 절차적 SFX/앰비언트 BGM | 인터뷰 확정 |
| 사망 페널티 | 소프트 코어 (장비·레벨 유지, `resource`/`block`/`food` 35% 묘비 드랍, 모닥불/스폰 부활) | 인터뷰 확정 |
| 개발 단계 | 문서 선행 작성 후 Phase 1~4 순차 구현·감사 보완 | 인터뷰 확정 |
| 타이틀/폰트 [Assumption] | `복셀 프론티어`, 시스템 한글 폰트 자동 탐색(`Noto Sans CJK KR` 등) | 보완 |

## 6. 기술 스택 및 아키텍처 원칙
- **언어/패키지**: Python 3.12 (`>=3.11`), `ursina`, `panda3d`, `pillow` (런타임), `pytest` (`requirements-dev.txt` / `.[dev]`) — 미사용 `numpy` 의존성은 제거함.
- **의존성 방향 (단방향)**:
  `app.py` → `render/*` → `game/*` → `world/*` → `core/*` ← `data/*`, `audio/*`
- **헤드리스 불변식**: `core/`, `world/`, `game/`, `data/`, `audio/`는 `ursina`, `panda3d`, `direct`를 import 할 수 없다.
- **고정 틱 시뮬레이션**: `SimulationEngine.step(dt)`는 `dt`를 `[0.0, 0.05]`로 클램프하고 순수 데이터 상태를 갱신한 뒤 `GameEvent` 리스트를 반환한다.
- **단일 진실 원천**: 블록/아이템/레시피/몬스터/바이옴 수치는 `src/voxel_frontier/data/catalog.py`에만 정의한다.
- **런타임 데이터 경로**: `core/config.py:resolve_runtime_root()`가 `VOXEL_FRONTIER_HOME` 환경변수 → 개발 리포 루트(`spec.md` 존재 시) → OS 사용자 데이터 디렉터리 순으로 단일 해석한다.

## 7. 런타임 및 실행 파이프라인
1. 진입점: `python -m voxel_frontier` (`src/voxel_frontier/__main__.py` → `app.main()`)
2. 초기화 순서:
   - `resolve_runtime_root()`로 런타임 경로(`saves/`, `.cache/audio/`) 준비
   - `data/i18n/ko.json` 로드 (언어 코드 패턴·경계 검증)
   - 절차적 텍스처 아틀라스(`voxel_atlas.png`) 및 절차적 WAV SFX 생성(캐시 존재 시 재사용)
   - Ursina 앱 생성 + 직교 카메라 설정 + 한글 폰트 적용
   - 메인 메뉴 화면 표시 (`title_screen`)
3. 월드 진입 시:
   - `SaveStore`로 슬롯 메타·플레이어·델타 로드(또는 신규 생성, 손상/심볼릭 링크 차단 시 토스트 안내)
   - `SimulationEngine` 인스턴스화 + 초기 청크(`LOAD_RADIUS=3`) 생성 + 초기 로드 청크 랜드마크 생성
   - `VoxelWorldRenderer`가 거리순 청크 메시 생성(프레임당 최대 `2`개, 수정 청크는 즉시 동기 리빌드)
4. 프레임 루프:
   - 입력 수집 → 직교 마우스 레이캐스트(`compute_ortho_ray_origin`, 구조물/작물/조건부 수면 피킹) → `InputState` 생성
   - `SimulationEngine.step(dt)` 실행 → `events` 반환
   - 이벤트 디스패치(오디오 재생, 히트 스톱/카메라 쉐이크, 플로팅 데미지, 토스트 알림)
   - 엔티티·조명·낮/밤 하늘색·UI 패널 동기화
   - `60.0s`마다 자동 저장

## 8. 디렉터리 구조

```text
voxel_frontier/
├── spec.md
├── designs.md
├── DESIGN_DECISIONS.md
├── BUILD_GUIDE.md
├── audit_roadmap.md
├── IMPLEMENTATION_SUMMARY.md
├── CHANGELOG.md
├── README.md
├── LICENSE
├── .gitlab-ci.yml
├── pyproject.toml
├── requirements.txt              # 런타임 의존성 전용
├── requirements-dev.txt          # 개발/테스트 의존성 (pytest)
├── docs/audit/
│   └── audit_report_1.md
├── saves/                        # 런타임 생성 월드 슬롯 (gitignore)
├── .cache/                       # 런타임 생성 오디오/아틀라스 캐시 (gitignore)
├── src/
│   └── voxel_frontier/
│       ├── __init__.py
│       ├── __main__.py
│       ├── app.py                # Ursina 엔트리포인트 및 씬/루프 조율
│       ├── core/
│       │   ├── __init__.py
│       │   ├── config.py         # VOXEL_FRONTIER_HOME / OS 사용자 데이터 경로 해석
│       │   ├── math_utils.py     # 결정론적 2D 노이즈, 시드 해시, 직교 레이 원점, 벡터/각도 헬퍼
│       │   ├── types.py          # Typed 계약 (dataclass / Enum)
│       │   └── events.py         # GameEvent 타입 및 payload
│       ├── data/
│       │   ├── __init__.py
│       │   ├── catalog.py        # 블록·아이템·레시피·바이옴·몬스터·보스 단일 카탈로그
│       │   └── i18n/
│       │       └── ko.json       # 한국어 UI 문자열 테이블
│       ├── world/
│       │   ├── __init__.py
│       │   ├── generator.py      # 시드 기반 무한 바이옴/강/산/나무/광석 생성기
│       │   ├── chunk.py          # Chunk 데이터 구조 및 월드 블록 get/set/델타/이웃 dirty
│       │   ├── mesher.py         # 노출면 컬링 + 코너 AO + 물 상면/측면 메시 버퍼 빌더
│       │   └── physics.py        # 복셀 AABB 충돌, 물 부력, DDA 레이캐스트(구조물/작물/수면 지원)
│       ├── game/
│       │   ├── __init__.py
│       │   ├── inventory.py      # 인벤토리·핫바·장비(장착/해제)·보관함 연산
│       │   ├── crafting.py       # 4스테이션 레시피 검증·제작·용광로 제련
│       │   ├── combat.py         # 콤보·히트박스·투사체·대시·스킬·데미지 계산
│       │   ├── entities.py       # 플레이어·몬스터·작물·낚시·탈것·투사체·드랍·묘비 상태
│       │   ├── day_night.py      # 낮/노을/밤 시간 및 습격 스케줄러
│       │   ├── save_store.py     # 다중 슬롯 델타 JSON 원자적 저장/로드 (심볼릭 링크·손상 방어)
│       │   └── simulation.py     # 헤드리스 통합 시뮬레이션 엔진
│       ├── audio/
│       │   ├── __init__.py
│       │   └── synth.py          # 순수 Python WAV 효과음/앰비언트 생성기
│       └── render/
│           ├── __init__.py
│           ├── atlas.py          # PIL 기반 복셀 픽셀 텍스처 아틀라스 생성
│           ├── ui_theme.py       # 색상/타이포 토큰 및 한글 폰트 로더
│           ├── world_renderer.py # Ursina 청크/물/구조물/광원/태양/하늘 렌더러
│           ├── entity_renderer.py# 복셀 캐릭터/몬스터(HP 바)/탈것/낚시찌/파티클/고스트 프리뷰
│           ├── audio_player.py   # Panda3D Sound 어댑터 (음소거 토글 포함)
│           └── hud.py            # 타이틀·월드 선택·HUD·인벤토리/제작/강화·보관함·웨이포인트·미니맵
└── tests/
    ├── test_world_generation.py
    ├── test_chunk_and_mesher.py
    ├── test_physics_and_raycast.py
    ├── test_combat_and_survival.py
    ├── test_inventory_and_crafting.py
    ├── test_save_store.py
    ├── test_simulation_loop.py
    ├── test_phase2_lifestyle_and_traps.py
    ├── test_phase3_transport_and_bosses.py
    ├── test_phase4_landmarks_and_upgrades.py
    └── test_audit_regressions.py
```

## 9. 핵심 동작 정의 및 상태 전이

### 9.1 게임 상태 (`GameMode`)
```text
TITLE -> WORLD_SELECT -> PLAYING
PLAYING <-> PAUSED (Esc)
PLAYING <-> INVENTORY (I)
PLAYING <-> STORAGE (F on chest)
PLAYING <-> WAYPOINT (F on waypoint_obelisk)
PLAYING -> DEAD (hp <= 0) -> PLAYING (Respawn 버튼)
PAUSED -> TITLE (저장 후 타이틀)
```

### 9.2 조작 키 매핑
| 입력 | 동작 | 비고 |
|---|---|---|
| `W/A/S/D` | 카메라 기준 수평 이동 | 90° 회전에 맞춰 방향 벡터 변환 (탈것 탑승 시 주행/항해) |
| `Space` | 점프 | 지상 또는 코요테 타임(`0.10s`) 내 |
| `Shift` | 회피 대시 | 무적 `0.24s`, 스태미나 `22`, 쿨타임 `0.65s` |
| `Q` / `E` | 카메라 -90° / +90° 스냅 회전 | 보간 `0.18s` |
| `마우스 휠` | 직교 카메라 줌 | `fov ∈ [12.0, 38.0]` |
| `1`~`9` | 핫바 슬롯 선택 | 0~8 인덱스 |
| `좌클릭` | 현재 슬롯 사용 | 무기=공격, 도구=채굴/벌목/경작/낚시, 씨앗=파종, 토템=소환, 탈것=배치, 블록/건물=배치(건축 모드 시) |
| `우클릭` | 보조 동작 | 블록/건물=빠른 배치, 음식/물약=섭취, 무기=강공격(스태미나 `18`, `1.55x`) |
| `Tab` / `B` | 건축 고스트 프리뷰 모드 토글 | `build_mode` ON/OFF |
| `T` | 건축물 90° 회전 (`build_rotation`) | `build_mode` 시 적용 |
| `R` / `V` / `C` | 액티브 스킬 1 / 2 / 3 | `whirlwind` / `ground_slam` / `vital_surge` |
| `F` | 상호작용 | 낚아올리기/하차/묘비 회수/탑승/작물 수확/모닥불(최초 회복+부활 지정)/작업대·용광로·요리 솥·연금대·보관함·웨이포인트 열기/문 토글 |
| `I` | 인벤토리/제작/강화 패널 토글 | |
| `M` | 미니맵 확장 토글 | |
| `F5` | 즉시 수동 저장 | 토스트 메시지 표시 |
| `Esc` | 열린 패널 닫기 또는 일시정지 | |

### 9.3 낮/밤 주기 및 습격 규칙
- `DAY_CYCLE_SECONDS = 360.0` (시작값 `time_of_day = 0.15`, 1일차 밝은 아침)
- 구간:
  - `DAY`: `0.00 <= t < 0.55`
  - `DUSK`: `0.55 <= t < 0.65`
  - `NIGHT`: `0.65 <= t < 0.90`
  - `DAWN`: `0.90 <= t < 1.00`
- 습격 트리거 플래그: `raid_pending = (phase == NIGHT and not night_raid_spawned_today)`
  - 1일차 밤: `2`마리(`slime` 1, `goblin` 1)
  - `n`일차 밤(`n >= 2`): `raid_count = min(10, 2 + n)` (`goblin`, `wolf`, `n>=3` 시 `rock_golem` 1마리 혼합)
  - 스폰 거리: 플레이어 또는 활성 모닥불 기준 `[14.0, 22.0]` 블록 외곽 지상 표면.

## 10. 시스템별 상세 명세
- **월드/청크**: `CHUNK_SIZE=16`, `WORLD_HEIGHT=48`, `SEA_LEVEL=14`, `LOAD_RADIUS=3`, `UNLOAD_RADIUS=4`. 신규 청크 로드 시 기존 인접 4청크(`cx±1`, `cz±1`)를 `dirty=True`로 표시해 경계면을 재컬링한다. 초기 로드 청크(`LOAD_RADIUS=3`)에도 랜드마크 배치 조건을 평가한다(세이브 복원 시 `claimed_landmarks` 복원 후 실행).
- **물리 & 레이캐스트**: 플레이어 충돌 박스 `width=0.62`, `height=1.75`. 수면(`water`) 진입 시 이동 속도 `0.68x`, 부력 상승(`jump` 유지 시 수면 유지). 직교 마우스 레이 원점은 `compute_ortho_ray_origin(cam_pos, cam_right, cam_up, mx, my, fov)`로 계산하며(`mouse.x`는 이미 `aspect_ratio`가 곱해진 UI 좌표), `raycast_voxel`은 블록뿐 아니라 `extra_targets`(`structures | crops`) 및 `include_water=True`(`rowboat`/`fishing_rod` 활성 시 수면 `y+1 == AIR`)를 지원한다.
- **채집/채굴**: 플레이어 중심 반경 `6.0` 블록 내 DDA 복셀 레이캐스트. 활성 핫바가 도구가 아닐 경우 `equipment["tool"]`을 폴백 도구(`effective_tool()`)로 사용한다. 도구 효율: 기본 `1.0x`, 곡괭이 vs 석재/광석 `2.5x`, 도끼 vs 원목/잎 `2.2x`. 채굴 중단 시 `mining_target=None`, `mining_progress=0.0`, `mining_needed=0.0`을 모두 초기화한다. 블록 파괴 시 드랍 아이템 엔티티 생성(`pickup_radius=2.1`, 자동 자석 흡입 `4.2`).
- **제작**: 인벤토리 기본 제작(티어 1), 반경 `4.5` 블록 내 `workbench` / `furnace` / `cooking_pot` / `alchemy_bench` 조건 검증.
- **방어 포탑(`arrow_turret`)**: 반경 `9.0` 블록 내 가장 가까운 적대 몬스터를 `1.35s` 주기로 자동 사격(**고정 피해 `18`**, `apply_defense=False`, 투사체 속도 `18.0`).
- **보관함(`chest`)**: 각 구조물 인스턴스당 독립 `18`슬롯(`chests[struct_id]`). 철거 시 내부 비어 있지 않은 모든 아이템을 바닥에 드랍하고 `chests.pop(struct_id, None)` 및 `active_chest_id` 초기화를 수행한다.
- **모닥불(`campfire`) 상호작용 및 철거**: `F` 상호작용 시 항상 `respawn_anchor`를 지정하며, 즉시 회복(`HP +20`)은 **미활성 모닥불의 최초 활성화(`not activated`) 1회에 한해** 적용한다(이후에는 반경 `4.5` 블록 내 온기 초당 회복 `+2.2 HP/s`만 작동). 철거 시 해당 좌표를 가리키는 `respawn_anchor`는 다른 활성 모닥불 또는 스폰 원점으로 복구한다.
- **사망/부활**: `hp <= 0` 시 `DEAD` 전환. 장착 슬롯(`weapon`, `tool`, `armor`), 레벨/경험치, 그리고 `potion`/`seed`/`structure`/`vehicle`/`summon`/장비류는 보존한다. 일반 인벤토리/핫바 내 **`ItemDef.kind ∈ {"resource", "block", "food"}` 및 `quantity >= 2`**인 스택의 `floor(qty * 0.35)`(최소 `1`)만 사망 위치 `gravestone`에 보관하고 `respawn_anchor`로 부활한다.

## 11. 경계 타입 및 계약 (`core/types.py`, `core/events.py`)

```python
class GameMode(str, Enum):
    TITLE = "title"
    WORLD_SELECT = "world_select"
    PLAYING = "playing"
    PAUSED = "paused"
    INVENTORY = "inventory"
    STORAGE = "storage"
    WAYPOINT = "waypoint"
    DEAD = "dead"

class DayPhase(str, Enum):
    DAY = "day"
    DUSK = "dusk"
    NIGHT = "night"
    DAWN = "dawn"

class BiomeId(str, Enum):
    MEADOW_RIVER = "meadow_river"
    FOREST = "forest"
    ROCK_SNOW_MOUNTAIN = "rock_snow_mountain"
    ANCIENT_CRYSTAL = "ancient_crystal"

class BlockId(IntEnum):
    AIR = 0; GRASS = 1; DIRT = 2; STONE = 3; SAND = 4; WATER = 5; SNOW = 6
    WOOD_LOG = 7; LEAVES = 8; PLANKS = 9; COBBLESTONE = 10
    COAL_ORE = 11; COPPER_ORE = 12; IRON_ORE = 13; CRYSTAL_ORE = 14
    CRYSTAL_BLOCK = 15; SLATE_STONE = 16; FLOWER_PATCH = 17
    BERRY_BUSH = 18; FARMLAND = 19; BRIDGE_PLANK = 20

@dataclass(slots=True)
class ItemStack:
    item_id: str      # catalog.ITEMS 키
    quantity: int     # 1 <= quantity <= max_stack

@dataclass(slots=True)
class StructureInstance:
    struct_id: str
    structure_type: str  # "campfire" | "workbench" | "furnace" | "chest" | "torch" | "wood_wall" | "stone_wall" | "wood_door" | "wood_stairs" | "arrow_turret" | "alchemy_bench" | "farmland_plot" | "cooking_pot" | "spike_trap" | "slow_trap" | "rail_track" | "waypoint_obelisk"
    x: int; y: int; z: int
    rotation: int        # 0..3 (90도 단위)
    is_open: bool = False
    hp: int = 100
    max_hp: int = 100
    cooldown: float = 0.0
    activated: bool = False  # 모닥불 최초 활성화 / 웨이포인트 활성화 여부

@dataclass(slots=True)
class ActionResult:
    ok: bool
    reason: str = ""     # 실패 사유 키 (i18n 매핑)
    data: dict = field(default_factory=dict)

@dataclass(slots=True)
class GameEvent:
    kind: str            # "block_broken" | "block_placed" | "attack_swing" | "hit" | "dash" | "skill_cast" | "pickup" | "level_up" | "player_hurt" | "player_dead" | "raid_start" | "turret_shot" | "door_toggle" | "toast" | "fishing_cast" | "fishing_bite" | "fishing_catch" | "crop_harvest" | "trap_trigger" | "boss_spawn" | "boss_aoe" | "boss_defeated" | "teleport" | "vehicle_toggle"
    payload: dict = field(default_factory=dict)
```

### 11.1 주요 브리지/API 시그니처
- `SimulationEngine.step(dt: float, inp: InputState) -> list[GameEvent]`
- `SimulationEngine.craft_item(recipe_id: str, count: int = 1) -> ActionResult`
- `SimulationEngine.upgrade_gear(slot_key: str) -> ActionResult`
- `SimulationEngine.interact_nearest() -> tuple[ActionResult, list[GameEvent]]`
- `SimulationEngine.effective_tool() -> tuple[float, str]`
- `SimulationEngine.teleport_to_waypoint(struct_id: str) -> tuple[ActionResult, list[GameEvent]]`
- `SimulationEngine.respawn_player() -> ActionResult`
- `InventoryState.unequip(slot_key: str) -> bool`
- `SaveStore.list_slots() -> list[WorldMeta]`
- `SaveStore.create_world(world_name: str, seed: int | None = None) -> WorldMeta`
- `SaveStore.save_world(meta: WorldMeta, snapshot: WorldSnapshot) -> ActionResult`
- `SaveStore.load_world(slot_id: str) -> tuple[WorldMeta, WorldSnapshot | None] | None`
- `SaveStore.delete_world(slot_id: str) -> bool`
- `resolve_runtime_root(override: Path | str | None = None) -> Path`
- `deterministic_seed(raw_seed: str) -> int`
- `compute_ortho_ray_origin(cam_pos, cam_right, cam_up, mx, my, fov) -> Vec3`

## 12. 영속성·설정·진행 정책
- 저장 위치: `<runtime_root>/saves/<slot_id>/` (`resolve_runtime_root()` 기준)
  - `meta.json` (`schema_version: 3`)
  - `player.json` (위치, 스탯, 인벤토리 `27`칸, 핫바 `9`칸, 장착 `3`칸, 부활 앵커, `defeated_bosses`, `gear_upgrades`)
  - `world_delta.json` (`schema_version: 3`, `deltas`, `structures`, `chests`, `gravestones`, `crops`, `vehicles`, `claimed_landmarks` — `v1`/`v2` 로드 시 누락 필드는 빈 리스트로 폴백)
- 원자적 쓰기: `.tmp` 작성 → `flush` + `os.fsync` → `os.replace` (대상 및 `.tmp`가 심볼릭 링크면 거부).
- 손상/변조 복원 정책: `load_world()`는 JSON/타입/경계 예외 시 경고 로그를 남기고 `None`을 반환한다. `_restore_snapshot()` 및 `WorldMap.ensure_chunk()`는 미등록 ID(`item_id`/`structure_type`/`BlockId`) 제거, 비유한(`NaN`/`Inf`) 좌표 정규화, 수량 `[1, max_stack]` 클램프, `gear_upgrades` `[0, 5]` 클램프를 수행한다.
- 리셋 정책: 월드 삭제는 명시적 확인 UI 클릭 시에만 `slot_id` 경로 검증(심볼릭 링크 거부 포함) 후 제거.

## 13. 확정 수식 (Formulas)
- **레벨업 필요 경험치**: `xp_to_next(lv) = 80 + (lv - 1) * 45 + (lv - 1) ** 2 * 10`
- **레벨업 성장**: `max_hp += 15`, `max_stamina += 8`, `base_attack += 2`, HP/스태미나 100% 회복
- **근접/원거리 데미지**: `raw = (base_attack + weapon_atk) * combo_mult * attack_type_mult * buff_mult`; `final = max(1, round(raw * 100 / (100 + target_def)))` (플레이어 원거리 투사체는 명중 시 대상 `ENEMIES[enemy_id].defense` 적용; 방어 포탑 `arrow_turret`은 고정 피해 `18`)
- **3타 콤보 배율**: `combo_mult ∈ [1.0, 1.15, 1.45]`, 강공격 `attack_type_mult = 1.55`, 콤보 유지 시간 `0.65s`
- **스킬 수식**:
  - `whirlwind` (`R`): 반경 `3.2`, 배율 `1.8x`, 스태미나 `25`, 쿨타임 `5.0s`
  - `ground_slam` (`V`): 반경 `3.8`, 배율 `2.3x`, 넉백 `7.5`, 스태미나 `32`, 쿨타임 `7.5s`
  - `vital_surge` (`C`): HP `+38% max_hp`, 5초간 **이동(`buff_speed_mult`) 및 공격(`buff_attack_mult`) 버프 `1.20x`**, 스태미나 `20`, 쿨타임 `12.0s`
- **허기 감소/회복**: 평소 `-0.22/s`, 대시 중 추가 `-0.08/s`. `hunger >= 60` 및 비전투 `5s` 경과 시 HP `+1.0/s`. `hunger <= 0` 시 HP `-1.5/s` (하한 `5.0`, 즉사 방지).
- **채굴 시간**: `mine_time = block_hardness / max(0.5, (tool_power + tool_upgrade_bonus) * affinity_mult)` (`tool_upgrade_bonus = 0.25 * lv`)
- **방어력 경감**: `damage_taken = max(1, round(enemy_atk * 100 / (100 + player_armor_def)))`
- **플래그 정의**:
  - `near_workbench` / `near_furnace` / `near_cooking_pot` / `near_alchemy_bench`: 플레이어 중심 `4.5` 블록 내 해당 구조물 존재
  - `is_invincible`: `dash_inv_timer > 0 or hit_inv_timer > 0` (`hit_inv_timer = 0.45s`)
  - `can_jump`: `on_ground or coyote_timer > 0` (`coyote_timer = 0.10s`)
  - `flawless_raid_clear`: 야간 습격 종료(`NIGHT → DAWN`) 시 습격 동안 `raid_damage_taken == 0`

## 14. 실데이터 기준표 (Real Data Reference)

### 14.1 플레이어 기본값
`max_hp=100`, `max_stamina=100`, `max_hunger=100`, `base_attack=8`, `base_def=0`, `move_speed=6.0`, `jump_velocity=8.4`, `gravity=24.0`, `dash_speed=16.5`, `dash_duration=0.20`, `dash_inv=0.24`, `dash_cost=22`, `dash_cd=0.65`, `pickup_radius=2.1`, `reach=6.0`.  
시작 핫바: `wood_sword`×1, `wood_pickaxe`×1, `wood_axe`×1, `torch`×4, `berry`×6, `planks`×12, `campfire`×1.

### 14.2 주요 블록 데이터
| ID | 이름 | solid | hardness | drop | tool |
|---|---|---:|---:|---|---|
| 1 | `grass` | True | 0.65 | `dirt` | none |
| 2 | `dirt` | True | 0.60 | `dirt` | none |
| 3 | `stone` | True | 1.40 | `cobblestone` | pickaxe |
| 4 | `sand` | True | 0.50 | `sand` | none |
| 5 | `water` | False | 999 | - | - |
| 6 | `snow` | True | 0.50 | `snow` | none |
| 7 | `wood_log` | True | 1.15 | `wood_log` | axe |
| 8 | `leaves` | True | 0.30 | `berry`(25%) / `wood_stick`(30%) | axe |
| 11 | `coal_ore` | True | 1.80 | `coal`×2 | pickaxe |
| 12 | `copper_ore` | True | 2.10 | `copper_ore`×1 | pickaxe |
| 13 | `iron_ore` | True | 2.50 | `iron_ore`×1 | pickaxe |
| 14 | `crystal_ore` | True | 3.00 | `crystal_shard`×1 | pickaxe |
| 18 | `berry_bush` | False | 0.35 | `berry`×2 | axe |

### 14.3 주요 무기/도구 및 방어구 샘플
| item_id | 이름 | kind | atk/def | speed/power | range | 비고 |
|---|---|---|---:|---:|---:|---|
| `wood_sword` | 목검 | weapon_sword | 10 | 0.32s | 2.5 | 시작 무기 |
| `stone_sword` | 석검 | weapon_sword | 16 | 0.32s | 2.6 | 작업대 |
| `iron_sword` | 철검 | weapon_sword | 28 | 0.30s | 2.7 | 작업대 |
| `crystal_sword` | 수정 대검 | weapon_sword | 42 | 0.31s | 2.9 | 작업대 |
| `wood_axe` | 나무 도끼 | weapon_axe | 12 | 0.46s | 2.4 | 벌목 `2.2x` |
| `wood_bow` | 목재 활 | weapon_bow | 13 | 0.52s | 14.0 | 스태미나 `8`, 방어력 적용 |
| `crystal_staff` | 수정 지팡이 | weapon_staff | 30 | 0.62s | 12.0 | 범위 `1.6`, 스태미나 `14`, 방어력 적용 |
| `wood_pickaxe` | 나무 곡괭이 | tool_pickaxe | 5 | 1.6 | 6.0 | 채굴 `2.5x` |
| `iron_pickaxe` | 철 곡괭이 | tool_pickaxe | 9 | 3.2 | 6.0 | 채굴 `2.5x` |
| `iron_armor` | 철 갑옷 | armor | DEF 24 | - | - | 장착 슬롯 |

### 14.4 몬스터 데이터
| enemy_id | 이름 | biome | HP | ATK | DEF | SPD | XP | 드랍 |
|---|---|---|---:|---:|---:|---:|---:|---|
| `slime` | 초원 슬라임 | `meadow_river` | 32 | 7 | 2 | 2.8 | 18 | `slime_gel`×1, `berry`(30%) |
| `goblin` | 숲 고블린 | `forest` / 야간 | 48 | 11 | 5 | 4.2 | 28 | `wood_log`(50%), `copper_ore`(30%) |
| `wolf` | 그림자 늑대 | `forest` / 야간 | 42 | 13 | 4 | 5.4 | 32 | `raw_meat`×1, `fiber`×1 |
| `rock_golem` | 바위 골렘 | `rock_snow_mountain` | 95 | 18 | 14 | 2.5 | 55 | `cobblestone`×3, `iron_ore`(50%) |
| `crystal_wisp` | 수정 정령 | `ancient_crystal` | 62 | 15 | 8 | 4.0 | 48 | `crystal_shard`×1 |

### 14.5 Phase 2~3 확장 ID
- 보스: `forest_guardian`, `mountain_golem_boss`, `crystal_lord`
- 농사/요리/낚시: `hoe`, `wheat_seed`, `wheat`, `fishing_rod`, `raw_fish`, `cooked_fish`, `hearty_stew`, `cooking_pot`, `alchemy_bench`, `farmland_plot`
- 함정/수송: `spike_trap`, `slow_trap`, `rail_track`, `minecart`, `rowboat`, `waypoint_obelisk`

## 15. 단계별 로드맵 및 Phase 2~4 상세 계약

### Phase 1 (완료 — `v0.1.0`)
- 무한 청크(`16×16×48`, 4바이옴) + 코어 물리/채굴/건축 + 쿼터뷰 직교 카메라 + 4종 무기 콤보/대시/스킬 3종 + 몬스터 5종 + 낮/밤·습격 + 제작/용광로/보관함/방어 포탑 + 다중 슬롯 델타 저장 + 절차적 오디오 + 한국어 UI + 헤드리스 테스트.

### Phase 2: 생활·방어 확장 (`v0.2.0`)
- **농사 (`CropState`)**:
  - `hoe`(괭이)로 `GRASS`/`DIRT` 경작 → `BlockId.FARMLAND` (잔디 경작 시 `wheat_seed` 20% 드랍; `FLOWER_PATCH`/`BERRY_BUSH` 채집 시 `wheat_seed` 25% 보너스 드랍).
  - `wheat_seed`(밀 씨앗)를 `FARMLAND` 또는 `farmland_plot` 위에 파종 → `crops[(x,y,z)] = CropState(crop_id="wheat", growth=0.0, stage=0)`.
  - 성장 수식: `rate = 3.2/s` (반경 4블록 내 `WATER` 존재 시), 비수원 `1.4/s`, 낮(`DAY`) 배율 `1.2x`. `stage = min(3, int(growth // 33.4))`.
  - 수확: `stage == 3`일 때 `F` 또는 채굴로 `wheat`×2 + `wheat_seed`×2 획득.
- **요리·연금 (`cooking_pot`, `alchemy_bench`)**:
  - `cooking_pot`: `cooked_fish`, `hearty_stew`, `bread`, `berry_jam` 제작 스테이션.
  - `alchemy_bench`: `hp_potion`(HP `+55`), `stamina_potion`(스태미나 `+100`, 15초 이속 `1.25x`), `power_elixir`(35초 공격 `1.35x`) 제작 스테이션.
  - 버프 확장: `PlayerState.buff_speed_mult` 추가 (`buff_attack_mult`와 함께 지속 시간 종료 시 `1.0` 복귀).
- **낚시 (`FishingState`)**:
  - `fishing_rod`(낚싯대)를 들고 반경 `6.5`블록 내 `WATER`를 조준/클릭 또는 `F` → `waiting`(`2.8~5.5s`) → `bite`(`2.6s` 창) → 클릭/`F` 시 `raw_fish`×1 + `XP +12` (20% 보너스: `wheat_seed` 또는 `crystal_shard`).
- **방어 함정 (`spike_trap`, `slow_trap`)**:
  - `spike_trap`: 반경 `0.95`블록 내 적대 몬스터에게 `0.90s` 주기 피해 `14` + `trap_trigger` 이벤트.
  - `slow_trap`: 반경 `1.25`블록 내 적대 몬스터에게 `slow_timer = 1.8s` (이동속도 `0.42x`).

### Phase 3: 수송·보스 토벌 (`v0.3.0`)
- **철로·광산 수레 (`rail_track`, `minecart`)**:
  - `rail_track`: 비고체 바닥 구조물(1회 제작 4개).
  - `minecart`: `VehicleEntity(kind="minecart")` — 철로 위에서 `F` 탑승/하차, 이동 속도 `12.5 blocks/s`, 인접 철로(`y±1` 허용) 자동 정렬.
- **강물 나룻배 (`rowboat`)**:
  - `rowboat`: `BlockId.WATER` 수면 위 설치 가능(`include_water=True` 피킹), `VehicleEntity(kind="rowboat")` — `F` 탑승/하차, 수면(`SEA_LEVEL + 0.05` / `wy + 0.85`) 이동 속도 `10.5 blocks/s`.
- **웨이포인트 석상 (`waypoint_obelisk`)**:
  - 설치 시 자동 활성화, `F` 상호작용 시 `GameMode.WAYPOINT` 텔레포트 선택 모달 오픈 → 선택한 석상 좌표로 즉시 이동 + `teleport` 이벤트(`origin, target`).
- **3대 바이옴 보스 & 소환 토템**:
  - 소환 아이템(`forest_totem`, `mountain_core`, `crystal_sigil`) 사용 시 플레이어 전방 `12`블록 표면에 보스 소환(`boss_spawn` 이벤트 + 상단 중앙 보스 HP 바).
  - `forest_guardian`(HP `680`): `<=50%` 2페이즈에서 `slime`/`goblin` 2마리 소환 + 반경 `4.5` 가시 충격파.
  - `mountain_golem_boss`(HP `950`): `<=50%` 2페이즈에서 반경 `4.2` 대지 강타 + 3방향 바위 투사체.
  - `crystal_lord`(HP `1200`): `<=50%` 2페이즈에서 5방향 수정 탄막 + `crystal_wisp` 1마리 소환.
  - 처치 기록: `defeated_bosses: list[str]` (3종 모두 처치 시 승리 토스트 + 자유 탐험 유지).
- **`flawless_raid_clear` 보상**:
  - 야간 습격 종료(`NIGHT → DAWN`) 시 `raid_damage_taken == 0`이면 `+60 XP`, `ration`×1, `(iron_ingot if day<=1 else crystal_shard)`×1 지급.
- **저장 스키마 `v2` → `v3`**: `world_delta.json`에 `crops`, `vehicles`, `claimed_landmarks` 포함(`v1`/`v2` 파일 로드 시 빈 리스트 폴백), `player.json`에 `defeated_bosses`, `gear_upgrades` 포함.

### Phase 4: 탐험 랜드마크 · 장비 강화 · UX 폴리시 · CI/CD 릴리스 기반 (`v0.4.0`)
- **바이옴 자연 랜드마크 & 보물 상자 (`landmark_claims`)**:
  - 스폰 원점으로부터 반경 `>= 28`블록 떨어진 청크 중 결정론적 해시(`hash2i(cx, cz, seed + 4099) % 10 == 0`)에 해당하는 청크가 최초 로드될 때(`__init__` 초기 로드 `LOAD_RADIUS=3` 청크 포함) 1회만 바이옴 유적(석재 기둥 + 횃불 + 보물 상자)을 배치한다.
  - 상자 보상: `meadow_river`/`forest`(산딸기·철광석·밀 씨앗·석탄), `rock_snow_mountain`(철 주괴·석탄·체력 물약), `ancient_crystal`(수정 조각·강화의 영약·비상 식량).
  - 중복 생성 방지를 위해 `claimed_landmarks: list[str]` (`"cx,cz"`)를 `world_delta.json` (`schema_version: 3`)에 저장한다(`v1`/`v2` 로드 시 빈 리스트 폴백).
- **장비 강화 시스템 (`gear_upgrades`)**:
  - `PlayerState.gear_upgrades: dict[str, int]` (`{"weapon": 0, "tool": 0, "armor": 0}`, 최대 `+5`).
  - 효과: 무기 강화당 `ATK +4`, 도구 강화당 `채굴 효율 +0.25/lv`, 방어구 강화당 `DEF +4`.
  - 비용표:
    - `0→1`: `copper_ingot`×2
    - `1→2`: `iron_ingot`×2
    - `2→3`: `iron_ingot`×3, `coal`×2
    - `3→4`: `crystal_shard`×3, `iron_ingot`×2
    - `4→5`: `crystal_shard`×5, `iron_ingot`×4
  - 조건: `near_workbench` 또는 `near_furnace` 충족 시 `SimulationEngine.upgrade_gear(slot_key) -> ActionResult`.
- **제작 UI 카테고리 필터**: `all | basic | station | build | smelt | gear` 탭으로 52종 레시피를 즉시 필터링.
- **전투/탐험 UX 폴리시**:
  - 피해를 입은 몬스터 머리 위 미니 HP 바(보스 제외; 보스는 상단 대형 바 유지).
  - 채굴 진행도 게이지(`mining_progress / mining_needed`) HUD 하단 표시.
  - 미니맵 마커: 플레이어(황금), 모닥불(주황), 웨이포인트(시안), 묘비(백색), 보스(자홍), 적대 몬스터(적색).
  - 태양 각도 이동(낮→노을→밤 회전) + 횃불/모닥불 미세 플리커 + 오디오 음소거 토글(`mute`).
- **GitLab CI/CD 파이프라인 (`.gitlab-ci.yml`)**: `test` → `smoke` → `build` → `release` (태그 `v*`).

## 16. 명령 및 검증 기준
- 런타임 의존성 설치: `pip install -r requirements.txt`
- 개발/테스트 의존성 설치: `pip install -r requirements-dev.txt` (또는 `pip install -e ".[dev]"`)
- 단위/통합 테스트: `PYTHONPATH=src pytest -v` (모든 테스트 `0` 실패)
- 게임 실행: `PYTHONPATH=src python3 -m voxel_frontier` (설치 후: `voxel-frontier`)
- 헤드리스 오프스크린 스모크: `xvfb-run -a -s "-screen 0 1280x720x24" env PYTHONPATH=src LIBGL_ALWAYS_SOFTWARE=1 python3 -m voxel_frontier --smoke-frames 12 --auto-start --demo-phase23 --screenshot /tmp/vf_smoke.png`
- 패키지 빌드 검증: `pip wheel --no-deps -w dist .` (또는 `python3 -m build`)
- 완료 판정: `pytest -v` PASS + 스모크 실행 종료 코드 `0` + 휠 빌드 검증 + `IMPLEMENTATION_SUMMARY.md` 증거 기록.

## 17. 보안 및 구현 경계
- 저장/로드/삭제의 모든 디렉터리와 JSON 파일(`meta.json`, `player.json`, `world_delta.json`, `.tmp`)은 **심볼릭 링크를 거부**하고 `saves_root` 하위로 `Path.resolve()` 경계 검증을 통과해야 한다.
- `load_i18n(lang)`의 `lang`은 `^[a-zA-Z0-9_-]{2,16}$` 패턴 및 `i18n` 디렉터리 하위 `resolve()` 경계 검증을 통과해야 한다.
- 외부 네트워크 호출 및 임의 코드 실행(`eval`, `exec`, `pickle`) 금지; 저장은 순수 JSON만 사용하며 손상/변조 JSON 입력 시 예외를 안전히 포착·정규화한다.
- `slot_id`는 `[a-zA-Z0-9_-]{1,40}`로 정규화한다.

## 18. 잔여 리스크
- **Panda3D 한글 `.ttc` 폰트 렌더링**: 일부 환경에서 `.ttc` 컬렉션 인덱스가 맞지 않거나 글리프가 누락될 수 있다 → `ui_theme.py`에서 로드 검증 및 폴백/경고 로그 처리.
- **원격 VM 소프트웨어 OpenGL 속도**: `xvfb-run` + llvmpipe에서는 프레임 속도가 데스크톱 GPU보다 낮으므로 스모크 검증은 프레임 수 제한(`--smoke-frames`)과 스크린샷 캡처(가능 시)로 수행.
- **실기기 수동 조작감 검증**: 물리 GPU/오디오 및 마우스 드래그·낚시 타이밍 체감은 사용자 로컬 환경에서 최종 확인 필요.
