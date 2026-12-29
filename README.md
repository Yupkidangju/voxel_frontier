# 복셀 프론티어 (Voxel Frontier)

> Python + Ursina(Panda3D) 기반 **2.5D 쿼터뷰 복셀 핵&슬래시 · 채집 · 건축 생존 게임** (`v0.7.1` — 거점·도로·다리·포탈·상점·안전지대 업그레이드 + Turn 9~11 전 기능 실실행 감사 최종 `PASS` 반영)
> 현재 규모: `21` 블록 · `20` 구조물 · `79` 아이템 · `57` 레시피 · `8` 몬스터/보스 · `8` 개척 마일스톤 · 절차적 거점(도시·마을·길가 여관)/도로/다리/포탈/상점 · `29` 절차적 WAV · `536` 한국어 i18n 키

## 주요 기능

### Phase 1: 코어 월드 · 전투 · 건축 · 저장
- **무한 청크 복셀 월드 (`16×16×48`)**: 시드 기반으로 들판·강변, 울창한 숲, 바위·설산, 고대 수정지대 4대 바이옴이 동적 생성되며, 노출면 컬링과 4단계 코너 AO 음영으로 입체감 있게 렌더링됩니다.
- **자유로운 지형 채굴 및 건축**: 모든 블록을 채굴해 자원으로 얻고, `Tab`/`B` 건축 모드 고스트 프리뷰(`T` 회전, 설치 가능 여부 및 효과 범위 링 표시)로 블록·성벽·문·계단·모닥불·작업대·용광로·보관함·횃불·자동 방어 포탑(`raycast_voxel` LOS)을 설치할 수 있습니다.
- **2.5D 쿼터뷰 직교 카메라**: `Q`/`E` 90° 단위 회전 및 마우스 휠 줌(`[12.0, 38.0]`) 지원.
- **핵&슬래시 전투 & 성장**: 검·도끼·활·수정 지팡이(구리 티어 곡괭이/갑옷 포함) + 3타 콤보, 강공격, 무적 회피 대시(`Shift`), 액티브 스킬 3종(`R` 회오리베기, `V` 대지강타, `C` 활력파동 — 클릭 가능·기력 비용 표기), 레벨업 성장, 히트 스톱·거리 감쇠 카메라 쉐이크·데미지 팝업·파티클.
- **낮/밤 주기 & 야간 습격**: 낮→해질녘(`dusk_warning`)→푸른 밤 조명 변화, 동적 광원, 일차별 야간 습격 웨이브(4일차+ `crystal_wisp` 합류, 새벽 습격자 철수), 실시간 문/벽 HP 방어전.
- **생존·소프트코어 사망/부활**: `HP` + `스태미나` + `허기`, 모닥불 부활 지정 및 온기 회복, 사망 시 장비/레벨/보스 증표(`kind="trophy"`) 유지 및 비장착 자원 35% 묘비 드랍(묘비 빛 기둥).
- **다중 월드 슬롯 델타 저장 (`v3`)**: 이름·시드를 지정한 월드 생성/불러오기/2단계 확인 삭제, `F5` 수동 저장 및 `60초` 자동 저장(2단계 3파일 원자적 JSON 교체, `v1`/`v2`/기존 `v3` 하위 호환, `--no-save` 임시 실행 지원).
- **절차적 에셋 & 한국어 UI**: 외부 에셋 다운로드 없이 고밀도 Pillow 복셀 아틀라스(`ATLAS_VERSION=3`, `32×32×2` `256×256`)·인라인 GLSL 130 셰이더와 순수 Python WAV 오디오(`SYNTH_VERSION=3`, 멀티바 음악 앰비언트 `6` + SFX `23`), 외부화된 한국어 문자열 테이블(`data/i18n/ko.json`, `536`키).

### Phase 2~4: 생활 · 방어 · 수송 · 보스 · 탐험 · 강화
- **농사 · 요리 · 연금 · 낚시**: 괭이 경작 → 밀 4단계 성장(바람 흔들림·수분 틴트) → 수확, 요리 솥(`cooking_pot`), 연금대(`alchemy_bench`), 강가 낚시 미니게임(`fishing_rod`, 포물선 캐스팅·현수선 낚싯줄·파동 출렁임), 분리형 공격/이속 버프 배지.
- **방어 함정 · 수송 · 웨이포인트**: 가시/감속 함정(`spike_trap`, `slow_trap`), 관성 철로/광산 수레(`minecart`, 경사/코스팅/뱅킹/레일 스파크), 관성 나룻배(`rowboat`, 수면 파동 부력/드리프트/물결, `X` 키로 배치된 탈것 회수 가능), 웨이포인트 석상(`waypoint_obelisk`, 회전 부유 수정·페이지네이션·바이옴·거리 표시).
- **3대 바이옴 보스 & 증표 제단**: `숲의 수호자`, `산악 골렘 군주`, `고대 수정 군주` (고유 바이옴 소환 공명 보너스, 2페이즈 AI, 보스 AoE 예고 링, 전원 처치 시 승리 모달) 및 증표 제단 3종(`forest_pedestal`/`mountain_pedestal`/`crystal_pedestal` 배치 가호 + 챔피언 보너스).
- **유적 랜드마크 & 장비 강화 (`+0 ~ +5`)**: 4바이옴 차별화 유적·전리품 상자(`claimed_landmarks`, 근접 발견), 슬롯형 장비 강화(비용/스탯 델타/스테이션 조건 미리보기).

### 유기적 연결성 및 완성도 강화 (`v0.5.0`)
- **모듈화된 헤드리스 아키텍처**: `simulation.py`를 `persistence`/`landmarks`/`lifestyle`/`defense`/`transport`/`bosses`/`milestones` 7개 서브모듈로 분해하고 `EventKind(str, Enum)` `34`종으로 이벤트 계약을 통합했습니다.
- **개척 마일스톤 (`[J]`)**: `개척의 첫걸음`부터 `프론티어의 영웅`까지 `8`개 목표가 채집·거점·제련·생활·습격·유적·이동·보스 루프를 유기적으로 연결합니다.
- **동적 다중 앰비언트 & 3D 시각 연출**: 바이옴/밤/보스 상태별 6트랙 앰비언트 자동 전환, 23종 효과음, 거리 기반 음량 감쇠·원거리 진동 억제.
- **고도화된 한국어 HUD/UX**: FIFO 토스트 큐(최대 4개 페이드), **8개 제작 탭**(`전체`/`기초`/`시설`/`건축`/`제련`/`요리`/`연금`/`장비`), 시설 `F` 연동 탭 오픈, `보유/필요` 비율·비활성 사유, 전 `79`종 툴팁, 야간 습격 배너, 월드 선택/웨이포인트 페이지네이션, 보관함 `백팩 모두 넣기`, 일시정지 설정(SFX/BGM 볼륨·그래픽 품질·전체화면·FPS 기본 OFF·조작키 안내), 미니맵 유적/시설/방위/수정 바이옴 힌트.

### 그래픽 및 물리 표현 대폭 업그레이드 (`v0.6.0`)
- **GLSL 130 지형·수면 셰이더 & 고밀도 `ATLAS_VERSION=3`**: 반구 조명·구름 그림자·2차 감쇠 점광원(6개)·선형 안개 `(56, 118)`·수정 자발광, CPU↔GPU 파동 동기화 수면(프레넬·수심 그라데이션·해안 포말), 수관 그림자·바이옴 틴트·`32×32×2` 타일 아틀라스, 구형 GPU/소프트웨어 렌더러 안전 폴백.
- **살아있는 월드 & 다관절 3D 모델 · 물리 VFX**: 흔들리는 화염/불씨, 회전 부유 제단·석상, 바람에 흔들리는 작물, 바이옴 부유 입자(꽃가루·반딧불이·눈송이·비전 입자), 고고도 복셀 구름; 다관절 영웅·5종 몬스터·3대 보스·상세 탈것·동적 높이 감쇠 접지 그림자; 복셀 바운스 3D 파편, 무기 티어별 가산 슬래시 호, 16분할 충격파, 보스 AoE 지상 예고 링, 현수선 낚싯줄, 채굴 균열 오버레이.
- **운동학 물리 · 스프링 카메라 · 화면 비네트 · 품질 토글**: 표면 마찰 감속·점프 버퍼·가변 점프·아르키메데스 수면 부력·대시 서브스테핑·계단 자동 스텝업, 질량/강인도 넉백, 포물선 활/바위 탄도 + DDA 표면 법선, 바운스·부유·곡선 유도 드랍, 관성 수레/나룻배; 지수 감쇠 카메라 추종/룩어헤드/부드러운 FOV 줌/대시 킥/착지 딥/방향성 트라우마 제곱 쉐이크, 저체력·수중·보스·습격 방사형 화면 비네트, 일시정지 `그래픽 품질`(`높음`/`보통`) 토글.

### 거점 · 도로 · 다리 · 포탈 · 상점 · 안전지대 업그레이드 (`v0.7.0`)
- **사실적 절차적 거점 배치**: 시작 지점 바로 옆 진입로로 연결되는 시작 도시(`start_city`)와 다중 링 도시·마을, 길가 여관(`2~4`곳)이 밀집 방지 최소 거리와 스폰 보호 구역을 준수해 시드마다 결정론적으로 생성됩니다.
- **A* 도로망 & 아치형 다리**: 모든 도시·마을·여관을 완만한 1블록 경사 도로와 강바닥 접지 교각·나룻배 통항(`y=15, 16`)을 보장하는 아치형 목조 다리(`BRIDGE_PLANK`)로 연결합니다.
- **도시·마을 무료 포탈 네트워크 (`PORTAL`)**: 모든 도시와 마을에 설치된 포탈 아치로 무료(`0G`) 순간이동이 가능하며, 모달에서 거점 유형(`[도시]`/`[마을]`), 바이옴, 거리, 좌표, 방문 여부를 한눈에 확인할 수 있습니다.
- **도시 상점 경제 (`SHOP`, `PlayerState.gold`)**: 채집 재료 `15`종과 기초 소비품 `7`종을 구매하고, 플레이어가 채집·제작한 `73`종 아이템을 판매할 수 있습니다(제작품 `+25~30%` 수익 보너스, 수학적 제로-차익거래, 보스 증표·제단 6종 및 장착 장비 보호).
- **여관 휴식 (`INN`) · 도시 공용 제작 시설 · 우호 NPC**: 도시·마을·길가 여관에서 무료 완전 회복·부활 지점 지정·아침까지 휴식을 지원하며, 도시 공용 제작 시설과 상인·여관 주인·포탈 관리인·경비병·마을 주민 5역할 3D NPC가 살아있는 거점 분위기를 연출합니다.
- **안전지대 & 거점 HUD/미니맵**: 도시·마을·여관 안전지대 내부에서는 몬스터 스폰·야간 습격·침입·전투·거점/다리 블록 파괴가 차단되며, 상단 중앙 안전지대 배지, 골드 표시, 최인접 거점 나침반, 미니맵 도로/다리/거점/포탈 오버레이 및 외곽 방향 핍이 실시간으로 안내합니다.

## 빠른 실행

```bash
python3 -m pip install -r requirements.txt
# 테스트/개발 환경
python3 -m pip install -r requirements-dev.txt
PYTHONPATH=src python3 -m voxel_frontier
```

자세한 설치·`VOXEL_FRONTIER_HOME`·`--no-save`·헤드리스 검증·CI/빌드 가이드는 [BUILD_GUIDE.md](BUILD_GUIDE.md)를 참고하세요.

## 조작 키

| 키 | 동작 |
|---|---|
| `WASD` | 카메라 기준 이동 (수레/나룻배 탑승 시 주행/항해) |
| `Space` | 점프 (물 속 부력 유지) |
| `Shift` | 회피 대시 (무적 프레임) |
| `Q` / `E` | 카메라 -90° / +90° 회전 |
| `마우스 휠` | 직교 카메라 줌 |
| `1` ~ `9` | 핫바 슬롯 선택 |
| `좌클릭` | 공격 / 채굴(장착 도구 폴백) / 도구 사용(괭이·낚싯대·씨앗·토템) / 건축 모드 시 배치 |
| `우클릭` | 강공격 / 블록·구조물·탈것 빠른 배치 / 음식·물약 섭취 |
| `R` / `V` / `C` | 액티브 스킬 (회오리베기 / 대지강타 / 활력파동, HUD 버튼 클릭 가능) |
| `Tab` / `B`, `T` | 건축 고스트 모드 토글 / 건축물 90° 회전 |
| `F` | 상호작용 (도시 상점·포탈·여관·우호 NPC·도시 공용 시설 / 시설 해당 제작 탭 바로 열기 / 탑승·하차 / 수확 / 낚아올리기 / 모닥불·보관함·석상·제단·문·묘비) |
| `X` | 근처 또는 탑승 중인 탈것(`minecart`/`rowboat`) 인벤토리 회수 |
| `I` | 인벤토리 · 제작(8탭·비율·툴팁) · 장비 장착/해제·강화(비용 미리보기) |
| `J` | 개척 목표 / 마일스톤 & 보스·제단 진행 패널 토글 |
| `M` | 미니맵 크기 전환 |
| `F5` / `Esc` | 수동 저장 / 상점·포탈·여관·인벤토리·조작키 모달 닫기 또는 일시정지(음소거·SFX/BGM 볼륨·그래픽 품질·전체화면·FPS·키 안내) |

## 테스트 및 패키징

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider
# 빠른 단위/통합 테스트 전용
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider --ignore=tests/e2e
python3 -m pip wheel --no-deps -w dist .
```

### Windows 데스크톱 앱 CI/CD → Release
- `.github/workflows/windows-release.yml`(Node 24 SHA 핀닝) + `voxel_frontier.spec`(PyInstaller `--onedir`)가 `main` 푸시·수동 실행 시 `VoxelFrontier.exe --self-check` 자가진단을 통과한 `VoxelFrontier-<version>-windows-x64.zip` 아티팩트를 생성하고, `pyproject.toml` 버전과 일치하는 `vX.Y.Z` 태그 푸시 시 GitHub Release를 자동 발행합니다.
- 다운로드한 ZIP 압축을 해제한 뒤 `VoxelFrontier/VoxelFrontier.exe`를 실행하면 됩니다. 상세 절차 및 GitLab CI 병행 안내(`.gitlab-ci.yml`)는 [BUILD_GUIDE.md](BUILD_GUIDE.md)를 참고하세요.

## 문서 구성 (`GHack/` D3D 기준)
- [spec.md](spec.md) — 마스터 명세서, 타입 계약, 수식, 실데이터 기준표
- [designs.md](designs.md) — UI/UX, 화면 흐름, 토큰, CTA, 34종 `EventKind` 매핑
- [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) — 핵심 기술 의사결정 기록 (ADR-001~014)
- [BUILD_GUIDE.md](BUILD_GUIDE.md) — 설치, 실행, `--no-save`, `--self-check`, 패키징, Windows/GitLab CI/CD 가이드
- [audit_roadmap.md](audit_roadmap.md) — Phase 1~4 로드맵, Turn 1~11 감사 보완, `v0.5.0`·`v0.6.0`·`v0.7.0`·`v0.7.1` 배포 이력
- [CHANGELOG.md](CHANGELOG.md) — 상세 변경 이력 (`[0.7.1]`~`[0.1.0]`)
- [IMPLEMENTATION_SUMMARY.md](IMPLEMENTATION_SUMMARY.md) — 구현 요약 및 검증 증거
- [LESSONS_LEARNED.md](LESSONS_LEARNED.md) — 엔지니어링 회고 및 교훈
- [SECURITY.md](SECURITY.md) — 보안 모델, 경로/역직렬화/AST 검증 경계 및 잔여 리스크
- [docs/audit/audit_report_1.md](docs/audit/audit_report_1.md) — Turn 1 독립 감사 리포트 (`HOLD`)
- [docs/audit/audit_report_2.md](docs/audit/audit_report_2.md) — Turn 2 재감사 리포트 (`PASS`)
- [docs/audit/audit_report_3.md](docs/audit/audit_report_3.md) — Turn 3 독립 감사 리포트 (`HOLD` — Windows 릴리스 파이프라인 보완)
- [docs/audit/audit_report_4.md](docs/audit/audit_report_4.md) — Turn 4 독립 감사 리포트 (`HOLD` — M1~M5/Turn 4 보완 완료)
- [docs/audit/audit_report_5.md](docs/audit/audit_report_5.md) — Turn 5 독립 감사 리포트 (`HOLD` — 그래픽·물리 Turn 5 보완 완료)
- [docs/audit/audit_report_6.md](docs/audit/audit_report_6.md) — Turn 6 재감사 리포트 (`PASS`, 지적 0건)
- [docs/audit/audit_report_7.md](docs/audit/audit_report_7.md) — Turn 7 Windows 10 실기기 집중 감사 리포트 (`HOLD` — 카메라·BGM·성능 전량 보완 완료)
- [docs/audit/audit_report_8.md](docs/audit/audit_report_8.md) — Turn 8 전 기능 실실행 종합 감사 리포트 (`HOLD` — 전 항목 보완 완료)
- [docs/audit/audit_report_9.md](docs/audit/audit_report_9.md) — Turn 9 `v0.7.0` 전 기능 실실행 종합 감사 리포트 (`HOLD` — Turn 8 `11/11 Verified`, `v0.7.0` 신규 항목 전량 보완 완료)
- [docs/audit/audit_report_10.md](docs/audit/audit_report_10.md) — Turn 10 `v0.7.1` 재감사 리포트 (`PASS` — Turn 9 `12/12 Verified`, 회귀·결함 0건)
- [docs/audit/audit_report_11.md](docs/audit/audit_report_11.md) — Turn 11 `v0.7.1` 최종 릴리스 승인 감사 리포트 (`PASS` — `IMP-F023` `Verified`, CI `52443606883` 4/4 `success`, 릴리스 ZIP 포렌식 무결성 승인, 결함 0건)
