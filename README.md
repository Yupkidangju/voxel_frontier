# 복셀 프론티어 (Voxel Frontier)

> Python + Ursina(Panda3D) 기반 **2.5D 쿼터뷰 복셀 핵&슬래시 · 채집 · 건축 생존 게임** (`v0.8.1` 정식 릴리스 — `v0.8.0` 5배 확장 + Meta-Audit #1 & Meta Re-Audit #1 플레이 가능성·프레임 안정성 하드닝 완료)
> 현재 규모: `40` 블록 (`ATLAS_VERSION=4` `8×8` `512×512`) · `40` 구조물 (`8` 제작대) · `380` 아이템 (`380/380` 전량 도달 가능 · `7`슬롯 장비 `120` · `10`종 3피스 세트) · `298` 레시피 · `15` 스킬 (`4`슬롯 `R/V/C/X`) · `40` 몬스터/보스 (일반 `24` + 중간보스 `8` + 레어보스 `5` + 메인보스 `3`) · `9` 상태이상 · `6` 작물 · `12` 어종/인양 · `8` 개척 마일스톤 · 절차적 거점/도로/다리/포탈/상점 · `29` 절차적 WAV · `1,280` 한국어 i18n 키

## 주요 기능

### Phase 1: 코어 월드 · 전투 · 건축 · 저장
- **무한 청크 복셀 월드 (`16×16×48`)**: 시드 기반으로 들판·강변, 울창한 숲, 바위·설산, 고대 수정지대 4대 바이옴이 동적 생성되며, 노출면 컬링과 4단계 코너 AO 음영으로 입체감 있게 렌더링됩니다.
- **자유로운 지형 채굴 및 건축**: 모든 블록(`40`종: 광석·원목·약초 확장 포함)을 채굴해 자원으로 얻고, `Tab`/`B` 건축 모드 고스트 프리뷰(`T` 회전, 설치 가능 여부 및 효과 범위 링 표시)로 블록·성벽·문·계단·모닥불·제작대 `7`종·보관함·횃불·가로등·자동 방어 포탑(`4`종)·함정(`5`종)을 설치할 수 있습니다.
- **2.5D 쿼터뷰 직교 카메라**: `Q`/`E` 90° 단위 회전 및 마우스 휠 줌(`[12.0, 38.0]`) 지원.
- **핵&슬래시 전투 & 성장**: `7`종 무기군(검·도끼·대검·단검·활·지팡이 + 보조장비 방패/화살통/마도서) + 특수 화살 `6`종·투척 폭탄 `3`종 + 3타 콤보, 강공격, 무적 회피 대시(`Shift`), `15`종 액티브 스킬 중 `4`슬롯(`R/V/C/X`) 장착 및 `K` 로드아웃, 공용 상태이상 `9`종, 레벨업 성장, 히트 스톱·거리 감쇠 카메라 쉐이크·데미지 팝업·파티클.
- **낮/밤 주기 & 야간 습격**: 낮→해질녘(`dusk_warning`)→푸른 밤 조명 변화, 동적 광원, 일차별 야간 습격 웨이브(4일차+ `crystal_wisp` 합류, 새벽 습격자 철수), 실시간 문/벽 HP 방어전.
- **생존·소프트코어 사망/부활**: `HP` + `스태미나` + `허기`, 모닥불 부활 지정 및 온기 회복, 사망 시 장비/레벨/골드/보스 증표(`kind="trophy"`) 유지 및 비장착 자원 35% 묘비 드랍(묘비 빛 기둥).
- **다중 월드 슬롯 델타 저장 (`v4`, `v1~v3` 무손실 마이그레이션)**: 이름·시드를 지정한 월드 생성/불러오기/2단계 확인 삭제, `F5` 수동 저장 및 `60초` 자동 저장(2단계 3파일 원자적 JSON 교체, `54`칸 배낭/`36`칸 `chest`·`large_chest`/`7`슬롯 장비/다중 보스 3페이즈·호위 부하/`elite_camps` 보존, `--no-save` 임시 실행 지원).
- **절차적 에셋 & 한국어 UI**: 외부 에셋 다운로드 없이 고밀도 Pillow 복셀 아틀라스(`ATLAS_VERSION=4`, `8×8` `512×512`)·`128×128` 캐릭터/몬스터/NPC 텍스처 통일·인라인 GLSL 130 셰이더와 순수 Python WAV 오디오(`SYNTH_VERSION=3`, 멀티바 음악 앰비언트 `6` + SFX `23`), 외부화된 한국어 문자열 테이블(`data/i18n/ko.json`, `1,280`키).

### Phase 2~4: 생활 · 방어 · 수송 · 보스 · 탐험 · 강화
- **농사 · 요리 · 연금 · 낚시**: 괭이 경작 → `6`종 작물 4단계 성장(바람 흔들림·수분 틴트) → 수확, 요리 솥(`36` 요리), 연금대(`35` 물약·비약·해독제·무기 코팅), 룬 제단(`28` 룬 각인), 바이옴·시간대별 `12`종 어종/인양 낚시 미니게임(`fishing_rod`/`crystal_fishing_rod`), 분리형 공격/이속 버프 배지.
- **방어 함정 · 수송 · 웨이포인트**: 가시/감속/맹독/화염/강철 덫 함정 `5`종, 화살/빙결/화염/수정 포탑 `4`종, 관성 철로/광산 수레(`minecart`), 관성 나룻배(`rowboat`, `X` 키 회수 가능), 웨이포인트 석상(`waypoint_obelisk`).
- **40종 몬스터 & 16보스 (일반 24 + 중간보스 8 + 레어보스 5 + 메인보스 3)**: 혼합 부하 편대, 전 몬스터 3단계 리쉬/원점복귀/원거리 디스폰 + 경량 `elite_camps` 재방문 복원 + `MAX_ACTIVE_MOBS=36` 캡, `5`종 레어보스 소환 미끼(`lure_*`), `3`대 바이옴 메인보스 & 증표 제단(`forest_pedestal`/`mountain_pedestal`/`crystal_pedestal`).
- **유적 랜드마크 & 장비 강화 (`+0 ~ +5`)**: 4바이옴 차별화 유적·전리품 상자(`claimed_landmarks`, 근접 발견), 슬롯형 장비 강화(비용/스탯 델타/스테이션 조건 미리보기).

### 컨텐츠 5배 확장 · 3단계 리쉬 · Opt-in `.glb` 인프라 · UI/HUD 개편 (`v0.8.0`)
- **모듈형 카탈로그 & 5배 스케일**: `data/catalog/` `12`모듈 분할, `380` 아이템(`380/380` 전량 도달 가능)·`298` 레시피(`8` 제작대: 맨손/작업대/용광로/대장간 모루/가죽 직조대/요리솥/연금대/룬 제단, `0` 미사용 자원, 엄격 비순환 DAG)·`15` 스킬(`9`종 스킬서 + 레벨 해금)·`40` 몬스터/보스·`10`종 3피스 방어구 세트·`374` 판매 품목 `Fraction` Bellman-Ford 제로-차익거래(`hyb=0.0`/`1.0` 모두 차익 `0`건, 중앙 마진 `1.2797`).
- **Opt-in 100만+ `.glb` 준비 인프라 (`tools/import_glb.py`, `render/model_loader.py`)**: 기본 `data/models/registry.json`은 빈 상태(`{}` — 번들 `.glb` `0`건, `0ms` 절차적 폴백)를 유지하며, 향후 사용자가 `.glb`를 지정할 때 `tools/import_glb.py`로 `1,000~2,500` tris + `128×128` PNG로 사전 변환·원자적 `--verify` 등록 후 필수 64-hex SHA-256 검증·Panda3D `NodePath`/`Actor` 호환 무해 폴백으로 적용할 수 있습니다.
- **UI/HUD 전면 개편**: `7`슬롯 장비창(전 슬롯 `[정보]` 툴팁·10종 확장 스탯·세트 효과), `54`칸 배낭(`380/380` 통일 필터·정렬·병합), `36`칸 보관함, `8`제작대 `11`카테고리/검색 제작창, 상점 카테고리 필터, `4`슬롯 스킬바(`R/V/C/X`)·`K` 스킬 로드아웃 모달, 활성 상태이상 바, 중간/레어보스 티어 보스바·미니맵 정예 캠프/레어보스 핍.

### 거점 · 도로 · 다리 · 포탈 · 상점 · 안전지대 (`v0.7.0`~`v0.7.1`)
- **사실적 절차적 거점 배치**: 시작 도시(`start_city`), 다중 링 도시·마을, 길가 여관(`2~4`곳), A* 1-Lipschitz 도로망, 나룻배 통항 아치형 다리, 무료 도시·마을 포탈(`PORTAL`), 제로-차익거래 도시 상점(`SHOP`), 무료 여관 휴식(`INN`, 부정 상태이상 정화 포함), 5역할 우호 NPC, 14점 안전지대 봉쇄.

## 빠른 실행

```bash
python3 -m pip install -r requirements.txt
# 테스트/개발 환경
python3 -m pip install -r requirements-dev.txt
PYTHONPATH=src python3 -m voxel_frontier
```

자세한 설치·`VOXEL_FRONTIER_HOME`·`--no-save`·`tools/import_glb.py` Opt-in CLI·헤드리스 검증·CI/빌드 가이드는 [BUILD_GUIDE.md](BUILD_GUIDE.md)를 참고하세요.

## 조작 키

| 키 | 동작 |
|---|---|
| `WASD` | 카메라 기준 이동 (수레/나룻배 탑승 시 주행/항해) |
| `Space` | 점프 (물 속 부력 유지) |
| `Shift` | 회피 대시 (무적 프레임) |
| `Q` / `E` | 카메라 -90° / +90° 회전 |
| `마우스 휠` | 직교 카메라 줌 |
| `1` ~ `9` | 핫바 슬롯 선택 |
| `좌클릭` | 공격 / 채굴(장착 도구 폴백) / 도구 사용(괭이·낚싯대·씨앗·토템·스킬서·미끼) / 건축 모드 시 배치 |
| `우클릭` | 강공격 / 블록·구조물·탈것 빠른 배치 / 음식·물약·스킬서·소환 미끼·투척 폭탄 사용 |
| `R` / `V` / `C` / `X` | 장착된 액티브 스킬 `1~4`번 슬롯 시전 (단 `X`는 비탑승 전투 중 4번 스킬 우선, 비전투·탑승 시 근처 탈것 회수 우선) |
| `K` | 스킬 로드아웃 모달 토글 (`15`종 스킬 중 `4`슬롯 장착/해제, 검색 비활성 `INVENTORY`에서도 전환 가능; 열람 중 시뮬레이션 일시정지) |
| `Tab` / `B`, `T` | 건축 고스트 모드 토글 / 건축물 90° 회전 |
| `F` | 상호작용 (도시 상점·포탈·여관·우호 NPC·도시 공용 시설 / 제작대 7종 매칭 탭 열기 / 탑승·하차 / 수확 / 낚아올리기 / 모닥불·보관함·석상·제단·문·묘비) |
| `I` | 인벤토리(7슬롯 장비·54칸 필터/정렬/병합 배낭) · 제작(8제작대·11탭·검색) · 강화 |
| `J` | 개척 목표 / 마일스톤 & 보스·제단 진행 패널 토글 (열람 중 시뮬레이션 일시정지) |
| `M` | 미니맵 크기 전환 |
| `F5` / `Esc` | 수동 저장 / 열린 모달(`SHOP`/`PORTAL`/`INN`/`INVENTORY`/`STORAGE`/`WAYPOINT`/`SKILLS`/`MILESTONES`) 닫기 또는 일시정지 |

## 테스트 및 패키징

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider
# 빠른 단위/통합 테스트 전용
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src pytest -v -p no:cacheprovider --ignore=tests/e2e
python3 -m pip wheel --no-deps -w dist .
```

### Windows 데스크톱 앱 CI/CD → Release
- `.github/workflows/windows-release.yml`(Node 24 SHA 핀닝) + `voxel_frontier.spec`(PyInstaller `--onedir`, `data/models` 포함)가 `main` 푸시·수동 실행 시 `VoxelFrontier.exe --self-check` 자가진단을 통과한 `VoxelFrontier-<version>-windows-x64.zip` 아티팩트를 생성하고, `pyproject.toml` 버전과 일치하는 `vX.Y.Z` 태그 푸시 시 GitHub Release를 자동 발행합니다.
- 다운로드한 ZIP 압축을 해제한 뒤 `VoxelFrontier/VoxelFrontier.exe`를 실행하면 됩니다. 상세 절차 및 GitLab CI 병행 안내(`.gitlab-ci.yml`)는 [BUILD_GUIDE.md](BUILD_GUIDE.md)를 참고하세요.

## 문서 구성 (`GHack/` D3D 기준)
- [spec.md](spec.md) — 마스터 명세서, 타입 계약, 수식, 실데이터 기준표
- [designs.md](designs.md) — UI/UX, 화면 흐름, 토큰, CTA, 34종 `EventKind` 매핑
- [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) — 핵심 기술 의사결정 기록 (`ADR-001`~`ADR-018`)
- [docs/design/v0.8.0_expansion_spec.md](docs/design/v0.8.0_expansion_spec.md) — `v0.8.0` 5배 컨텐츠 확장·3단계 리쉬·Opt-in `.glb` 마스터 설계 명세
- [BUILD_GUIDE.md](BUILD_GUIDE.md) — 설치, 실행, `--no-save`, `--self-check`, `tools/import_glb.py`, 패키징, Windows/GitLab CI/CD 가이드
- [audit_roadmap.md](audit_roadmap.md) — Phase 1~4 로드맵, Turn 1~13 감사 및 Meta-Audit #1·재감사 #1 보완, `v0.5.0`~`v0.8.1` 이력
- [CHANGELOG.md](CHANGELOG.md) — 상세 변경 이력 (`[0.8.1]`~`[0.1.0]`)
- [IMPLEMENTATION_SUMMARY.md](IMPLEMENTATION_SUMMARY.md) — 구현 요약 및 실측 검증 증거
- [LESSONS_LEARNED.md](LESSONS_LEARNED.md) — 엔지니어링 회고 및 교훈
- [SECURITY.md](SECURITY.md) — 보안 모델, 경로/역직렬화/AST/Opt-in `.glb` 검증 경계 및 잔여 리스크
- [docs/audit/audit_report_1.md](docs/audit/audit_report_1.md) ~ [docs/audit/audit_report_11.md](docs/audit/audit_report_11.md) — Turn 1~11 독립 감사 리포트 (`v0.7.1` 최종 승인 `PASS`)
- [docs/audit/audit_report_12.md](docs/audit/audit_report_12.md) — Turn 12 `v0.8.0` 전수 실실행 종합 감사 리포트 (`HOLD` → 2 Critical + 17 Major + 11 Minor 전량 보완)
- [docs/audit/audit_report_13.md](docs/audit/audit_report_13.md) — Turn 13 `v0.8.0` 독립 재감사 리포트 (**`PASS`**, Turn 12 `31/31` + 보너스 `5`건 `Verified`, `v0.8.0` 릴리스 최종 승인)
- [docs/audit/meta_audit_report_1.md](docs/audit/meta_audit_report_1.md) — Meta-Audit #1 교차-시스템 플레이 가능성·프레임 안정성 감사 리포트 (`META-F001`~`META-F009` 전량 보완)
- [docs/audit/meta_audit_report_2.md](docs/audit/meta_audit_report_2.md) — Meta Re-Audit #1 독립 재감사 리포트 (`META-F001`~`F007`·`F009` `Verified`, `META-F011` 수정 후 `v0.8.1` 릴리스 발행)
