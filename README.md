# 복셀 프론티어 (Voxel Frontier)

> Python + Ursina(Panda3D) 기반 **2.5D 쿼터뷰 복셀 핵&슬래시 · 채집 · 건축 생존 게임** (`v0.4.0`, Phase 1~4 전체 구현 완료)

## 주요 기능

### Phase 1: 코어 월드 · 전투 · 건축 · 저장
- **무한 청크 복셀 월드 (`16×16×48`)**: 시드 기반으로 들판·강변, 울창한 숲, 바위·설산, 고대 수정지대 4대 바이옴이 동적 생성되며, 노출면 컬링과 4단계 코너 AO 음영으로 입체감 있게 렌더링됩니다.
- **자유로운 지형 채굴 및 건축**: 모든 블록을 채굴해 자원으로 얻고, `Tab`/`B` 건축 모드 고스트 프리뷰(`T` 회전)로 블록·성벽·문·계단·모닥불·작업대·용광로·보관함·횃불·자동 방어 포탑을 설치할 수 있습니다.
- **2.5D 쿼터뷰 직교 카메라**: `Q`/`E` 90° 단위 회전 및 마우스 휠 줌(`[12.0, 38.0]`) 지원.
- **핵&슬래시 전투 & 성장**: 검·도끼·활·수정 지팡이 4종 무기 + 곡괭이, 3타 콤보, 강공격, 무적 회피 대시(`Shift`), 액티브 스킬 3종(`R` 회오리 베기, `V` 대지 강타, `C` 활력 파동), 레벨업 스탯 성장, 히트 스톱·화면 흔들림·데미지 팝업·파티클.
- **낮/밤 주기 & 야간 습격**: 낮→노을→푸른 밤 조명 변화, 가까운 횃불/모닥불 동적 광원, 일차별 야간 습격 웨이브, 자동 사격 방어 포탑.
- **생존·소프트코어 사망/부활**: `HP` + `스태미나` + `허기`, 모닥불 부활 지정 및 온기 회복, 사망 시 장비/레벨 유지 및 비장착 자원 35% 묘비 드랍.
- **다중 월드 슬롯 델타 저장 (`v3`)**: 이름·시드를 지정한 월드 생성/불러오기/2단계 확인 삭제, `F5` 수동 저장 및 `60초` 자동 저장(원자적 JSON 교체, `v1`/`v2` 하위 호환).
- **절차적 에셋 & 한국어 UI**: 외부 에셋 다운로드 없이 Pillow 복셀 아틀라스와 순수 Python WAV 효과음/앰비언트 BGM 생성, 외부화된 한국어 문자열 테이블(`data/i18n/ko.json`).

### Phase 2: 생활 · 방어 확장
- **농사**: 괭이(`hoe`)로 땅 경작 → 밀 씨앗(`wheat_seed`) 파종 → 수원/낮 가속 4단계 성장 시각화 → `F`/채굴 수확(`wheat`×2, `wheat_seed`×2).
- **요리 & 연금**: 요리 솥(`cooking_pot` — 구운 생선, 빵, 산딸기 잼, 든든한 스튜), 연금대(`alchemy_bench` — 체력 물약, 기력 물약, 강화의 영약), 공격/이동 속도 버프 배지.
- **낚시**: 낚싯대(`fishing_rod`) 강가 캐스팅 → 입질 타이밍 미니게임 → 생선(`raw_fish`) & `+12 XP` (+보너스 아이템).
- **방어 함정**: 가시 함정(`spike_trap` 주기 피해), 감속 함정(`slow_trap` 이동 속도 `0.42x`).

### Phase 3: 수송 · 보스 토벌
- **철로 & 광산 수레**: `rail_track` 위 `minecart` 배치 후 `F` 탑승/하차 및 고속 주행(`12.5 blocks/s`).
- **강물 나룻배**: 수면 위 `rowboat` 배치 후 `F` 탑승/하차 및 고속 항해(`10.5 blocks/s`).
- **웨이포인트 석상**: `waypoint_obelisk` 설치 후 `F` 상호작용으로 순간이동 모달(`WAYPOINT`) 오픈.
- **3대 바이옴 보스 토벌**: 소환 토템(`forest_totem`, `mountain_core`, `crystal_sigil`)으로 `숲의 수호자`, `산악 골렘 군주`, `고대 수정 군주` 소환 — 2페이즈 패턴 AI, 상단 중앙 보스 HP 바, 증표 드랍, 전원 토벌 메시지.
- **야간 무피격 습격 보상**: 습격 동안 피해를 받지 않고 새벽을 맞으면 `+60 XP`, 비상 식량, 광물 지급.

### Phase 4: 탐험 · 강화 · 시각 마감 · GitLab CI/CD
- **유적 랜드마크 & 전리품 보관함**: 청크 탐색 시 바이옴별 유적 구조물과 전리품 보관함(`loot_*`)이 중복 없이 1회 생성되어 저장(`claimed_landmarks`)됩니다.
- **장비 강화 (`+0 ~ +5`)**: 작업대/용광로 근처에서 인벤토리(`I`) 패널로 무기(공격력 `+4/lv`), 갑옷(방어력 `+4/lv`), 도구(채굴 속도 `+0.25/lv`)를 강화할 수 있습니다.
- **UX/비주얼 마감**: 제작 카테고리 필터(`전체/기본/시설/건축/제련/장비`), 일반 몬스터 머리 위 미니 HP 바, 채굴 진행도 게이지, 미니맵 동적 마커, 태양 회전 및 불빛 플리커, 일시정지 오디오 음소거 토글.
- **GitLab CI/CD 파이프라인**: `.gitlab-ci.yml`에 `test_headless` → `smoke_offscreen` → `build_package` → `release_tag`(`vX.Y.Z` 태그 릴리스) 4단계를 정의했습니다.

## 빠른 실행

```bash
python3 -m pip install -r requirements.txt
# 테스트/개발 환경
python3 -m pip install -r requirements-dev.txt
PYTHONPATH=src python3 -m voxel_frontier
```

자세한 설치·`VOXEL_FRONTIER_HOME` 경로 설정·헤드리스 검증·CI/빌드 가이드는 [BUILD_GUIDE.md](BUILD_GUIDE.md)를 참고하세요.

## 조작 키

| 키 | 동작 |
|---|---|
| `WASD` | 카메라 기준 이동 (수레/나룻배 탑승 시 주행/항해) |
| `Space` | 점프 (물 속 부력 유지) |
| `Shift` | 회피 대시 (무적 프레임) |
| `Q` / `E` | 카메라 -90° / +90° 회전 |
| `마우스 휠` | 직교 카메라 줌 |
| `1` ~ `9` | 핫바 슬롯 선택 |
| `좌클릭` | 공격 / 채굴(장착 도구 폴백 지원) / 도구 사용(괭이·낚싯대·씨앗·토템) / 건축 모드 시 배치 |
| `우클릭` | 강공격 / 블록·구조물·탈것 빠른 배치 / 음식·물약 섭취 |
| `R` / `V` / `C` | 액티브 스킬 (회오리 베기 / 대지 강타 / 활력 파동) |
| `Tab` / `B`, `T` | 건축 고스트 모드 토글 / 건축물 90° 회전 |
| `F` | 상호작용 (탑승·하차 / 수확 / 낚아올리기 / 모닥불·작업대·용광로·요리 솥·연금대·보관함·석상·문·묘비) |
| `I` | 인벤토리 · 제작(카테고리 필터) · 장비 장착/해제·강화 패널 |
| `M` | 미니맵 크기 전환 |
| `F5` / `Esc` | 수동 저장 / 일시정지(음소거 토글 포함) |

## 테스트 및 패키징

```bash
PYTHONPATH=src pytest -v
python3 -m pip wheel --no-deps -w dist .
```

### Windows 데스크톱 앱 CI/CD → Release
- `.github/workflows/windows-release.yml` + `voxel_frontier.spec`(PyInstaller `--onedir`)가 `main` 푸시·수동 실행 시 `VoxelFrontier-<version>-windows-x64.zip` 아티팩트를 생성하고, `vX.Y.Z` 태그 푸시 시 GitHub Release를 자동 발행합니다.
- 다운로드한 ZIP 압축을 해제한 뒤 `VoxelFrontier.exe`를 실행하면 됩니다. 상세 절차는 [BUILD_GUIDE.md](BUILD_GUIDE.md)를 참고하세요.

## 문서 구성 (`GHack/` D3D 기준)
- [spec.md](spec.md) — 마스터 명세서, 타입 계약, 수식, 실데이터 기준표
- [designs.md](designs.md) — UI/UX, 화면 흐름, 토큰, CTA, 이벤트 매핑
- [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) — 핵심 기술 의사결정 기록 (ADR-001~009)
- [BUILD_GUIDE.md](BUILD_GUIDE.md) — 설치, 실행, 패키징, Windows/GitLab CI/CD 가이드
- [audit_roadmap.md](audit_roadmap.md) — Phase 1~4 로드맵, 감사 보완, 검증 게이트
- [CHANGELOG.md](CHANGELOG.md) — 변경 이력
- [IMPLEMENTATION_SUMMARY.md](IMPLEMENTATION_SUMMARY.md) — 구현 요약 및 검증 증거
- [docs/audit/audit_report_1.md](docs/audit/audit_report_1.md) — Turn 1 독립 감사 리포트 (`HOLD`)
- [docs/audit/audit_report_2.md](docs/audit/audit_report_2.md) — Turn 2 재감사 리포트 (`PASS`)
