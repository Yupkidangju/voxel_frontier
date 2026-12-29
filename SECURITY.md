# 복셀 프론티어 (Voxel Frontier) — 보안 정책 및 경계 명세 (`SECURITY.md`)

> 문서 버전: `0.7.1` (거점·도로·다리·포탈·상점·안전지대 업그레이드 + Turn 7~11 감사 최종 `PASS` 반영) | 기준 문서: `spec.md` §17, `DESIGN_DECISIONS.md`

---

## 1. 보안 모델 및 범위
- **애플리케이션 성격**: 복셀 프론티어는 **싱글플레이 전용 로컬 데스크톱 애플리케이션**입니다(`spec.md` §4 Non-Goals). 네트워크 통신, 원격 서버 연동, 멀티플레이, 외부 3D/오디오 에셋 다운로드 기능이 없습니다.
- **보호 대상(위협 범위)**:
  - 손상·변조된 세이브 JSON (`meta.json`, `player.json`, `world_delta.json`)
  - 심볼릭 링크 공격 및 경로 트래버설 (`saves/`, `data/i18n/`, 런타임 캐시)
  - 임의 코드 실행 및 위험한 직렬화 모듈 사용
  - 비-ASCII / 한글 Windows 경로 처리 오류
  - 손상된 캐시 에셋(`.cache/voxel_atlas.png`, `.cache/audio/*.wav`)
  - 비정상 수치 입력(`NaN`, `Inf`, `bool` 혼입, 초대형 정수 `10**400`)
  - UI 토스트/대화상자를 통한 내부 예외 원문·트레이스백 노출

---

## 2. 파일시스템 및 경로 경계

### 2.1 세이브 저장소 (`src/voxel_frontier/game/save_store.py`)
- **슬롯 ID 검증**: `SLOT_ID_RE = re.compile(r"\A[a-zA-Z0-9_-]{1,40}\Z")` (`fullmatch()` 사용으로 후행 개행 `\n` 차단). `sanitize_slot_id()`는 허용 문자 외 치환·트림 후 비어 있으면 `world_<1000..9999>`로 폴백하고 최대 `36`자로 자릅니다.
- **디렉터리/파일 경계 및 심볼릭 링크 거부**:
  - `SaveStore.__init__(saves_root)` (`SEC-F006`): `Path(saves_root)` 자체의 `is_symlink()` 여부를 `resolve()`/`mkdir()` 전에 사전 거부합니다.
  - `SaveStore._slot_dir(slot_id)`: 문자열 타입 및 정규식 검증, `raw_target.is_symlink()` 거부, `target.parent == self.root` 및 `target.is_relative_to(self.root)` 검증.
  - `SaveStore._safe_slot_file(slot_dir, filename)`: `raw_path.is_symlink()` 거부, `resolved.parent == slot_dir` 및 `resolved.is_relative_to(self.root)` 검증.
  - `_stage_tmp_text(path, text)`: 대상 파일 및 `.tmp` 파일의 심볼릭 링크 여부를 사전 검사한 뒤 UTF-8로 기록·`flush()`·`os.fsync(fp.fileno())` 수행. 예외(`BaseException`) 시 `.tmp` 정리.
  - `delete_world()`: `_slot_dir()` 통과 후 심볼릭 링크/비디렉터리를 재거부하고 `shutil.rmtree()` 실행.
- **2단계 3파일 원자적 커밋 (`save_world`)**:
  1. 3개 파일(`meta.json`, `player.json`, `world_delta.json`)과 각 `.tmp`에 대한 사전 심볼릭 링크 검사.
  2. `json.dumps(..., allow_nan=False)` 사전 직렬화로 `NaN`/`Inf` 쓰기 원천 차단.
  3. 3개 `.tmp` 스테이징 + `fsync` 완료 후 순차 `os.replace()` 커밋, 실패 시 미커밋 `.tmp` 정리.
  4. 커밋 성공 후에만 메모리 `meta.updated_at` (`timespec="microseconds"`) 및 `meta.schema_version = CURRENT_SCHEMA_VERSION` 갱신.
- **로드 방어 (`list_slots`, `load_world`)**: 심볼릭 링크·유효하지 않은 `slot_id` 건너뛰기, `meta.slot_id == 디렉터리명` 일치 검사, `(OSError, json.JSONDecodeError, ValueError, KeyError, TypeError, OverflowError)` 포착 후 경고 로그 및 안전 폴백(`None`).

### 2.2 런타임 루트·로깅·오류 표시·공급망 (`core/config.py`, `app.py`, `packaging/pyinstaller_entry.py`, `.github/workflows/windows-release.yml`)
- `resolve_runtime_root(override=None)` 우선순위:
  1. 명시적 `override.expanduser().resolve()`
  2. `VOXEL_FRONTIER_HOME` 환경변수
  3. 개발 체크아웃 루트 (`not getattr(sys, "frozen", False)` 이고 `spec.md` 존재 시)
  4. OS 사용자 데이터 디렉터리 (`%LOCALAPPDATA%/voxel_frontier`, `~/Library/Application Support/voxel_frontier`, `$XDG_DATA_HOME/voxel_frontier` 또는 `~/.local/share/voxel_frontier`)
- **회전 로그 & 심볼릭 링크 차단 (`SEC-F005`)**:
  - `app.py:_configure_logging()`과 `packaging/pyinstaller_entry.py:_configure_bootstrap_logging()` 모두 `logs/` 디렉터리와 `voxel_frontier.log`의 `is_symlink()`를 거부하고 `resolve().is_relative_to(root_resolved)` 경계를 검증한 뒤 `RotatingFileHandler(maxBytes=2_000_000, backupCount=3, encoding="utf-8")`로 기록합니다.
- **오류 메시지 비노출**:
  - `app.py`의 `manual_save()` 및 `return_to_title()` 실패 시 기술적 사유(`res.reason`)는 `logger.warning()`으로 `<runtime_root>/logs/voxel_frontier.log`에만 기록하고, HUD 토스트에는 안전한 한국어 안내(`tr("toast.save_failed")`)만 표시합니다.
  - PyInstaller 창 모드(`sys.frozen`, `win32`, 비대화형 플래그 제외) 치명적 오류 대화상자(`ctypes.windll.user32.MessageBoxW`) 역시 상세 트레이스백 대신 예외 클래스명(`type(exc).__name__`)과 로그 경로만 표시합니다(`tkinter` 미사용).
- **스모크·자가진단 격리 (`--no-save`, `--self-check`)**:
  - `--no-save` 플래그(및 `main()`/`VoxelFrontierApp.__init__()` 공통 `smoke_frames > 0` 기본값) 시 `SaveStore` 자체를 초기화하지 않아 `saves/` 디렉터리를 생성하지 않습니다.
  - `--self-check`(`app.py:_run_self_check()`)는 필수 모듈 import·`ko.json`·아틀라스·29 WAV·`SimulationEngine` 1틱 및 실행 전 부재했던 `saves/`가 새로 생성되지 않았음을 검증하며, `.github/workflows/windows-release.yml`에서 패키징 전 `VoxelFrontier.exe --self-check`로 실실행됩니다.
- **CI 공급망 핀닝 (`SEC-F005`)**: `.github/workflows/windows-release.yml`의 모든 외부 GitHub Actions(`uses:`)는 Node 24 호환 40자리 전체 커밋 SHA로 고정되어 있습니다.

### 2.3 다국어 리소스 로더 (`src/voxel_frontier/data/catalog.py`)
- `_LANG_RE = re.compile(r"\A[a-zA-Z0-9_-]{2,16}\Z")`로 `lang` 검증(`fullmatch()` + `\A...\Z`로 후행 개행 원천 차단).
- `load_i18n(lang)`에서 `i18n_root = (Path(__file__).parent / "i18n").resolve()` 기준으로 `raw_path.is_symlink()` 거부 및 `path.parent == i18n_root` / `path.is_relative_to(i18n_root)` 경계 검증 수행.

---

## 3. 역직렬화 · 입력 · 캐시 무결성
- **코어 수치 정규화 (`core/types.py`, `game/entities.py`, `game/inventory.py` — `SEC-F007`)**:
  - `_finite_float()`: `bool` 거부, `OverflowError` 포착, `math.isfinite()` 강제.
  - `_safe_int()`: `bool`/`None`/비유한 `float` 거부, `OverflowError` 포착.
  - `MAX_DAY_NUMBER = 1_000_000`.
  - `CropState.from_dict`: `0 <= y < WORLD_HEIGHT`, 유효 `crop_id`(`VALID_CROP_IDS`), `growth` 기반 `stage` 일관 정규화.
  - `VehicleEntity.from_dict` / `GravestoneEntity.from_dict`: 빈 문자열·공백·비문자열 ID 거부.
  - `InventoryState.add_item`/`remove_item`/`consume_slot`: `bool`·비정수·`<= 0` 수량 거부.
- **청크 델타 및 좌표 정수 검증 (`world/chunk.py:sanitize_world_deltas`/`ensure_chunk`, `game/save_store.py:load_world`, `core/math_utils.py:floor_div_mod`)**: 로드·초기화·내보내기 전 구간에서 비-`dict` 버킷 무시, `_CANON_INT_RE` 기반 정규 ASCII 청크/좌표 키 검증(`_MAX_CANON_INT_LEN=300`, `_MAX_WORLD_COORD=10_000_000`), `bool` 제외 엄격 정수 `BlockId`, `1 <= wy < WORLD_HEIGHT`, 청크 소유권(`key_cx == cx and key_cz == cz`) 검증, `int` 입력에 대한 정확한 `divmod` 분기(`10**400` `OverflowError` 및 IEEE-754 경계 오차 차단).
- **스냅샷 상한 검증 (`game/persistence.py`, `world/chunk.py`, `SEC-F007` + `SEC-F008` + `v0.7.0`)**: `_MAX_DROP_TTL=180.0`, `_MAX_BUFF_MULT=5.0`, `_MAX_BUFF_TIMER=3600.0`, `_MAX_SKILL_CD=600.0`, `_MAX_COORD_ABS=10_000_000`(`world/chunk.py`·`entities.py` `CropState.from_dict`·런타임 `1e7` 상한과 단일 일치), `_MAX_STRUCT_HP=1_000_000`, `_MAX_LEVEL=1_000`, `_MAX_COUNTER=1_000_000_000`, `_MAX_BASE_STAT=100_000`(`max_hp`/`max_stamina`/`max_hunger` 포함), `_MAX_ID_LEN=64`, 중복 `struct_id` 및 공백 변형·대응 상자 구조물이 없는 고아 `chests` 키 정리. `player.json`의 `gold`는 `bool` 및 비-`int`를 거부(`0` 폴백)하고 `[0, _MAX_COUNTER]`(`0..1_000_000_000`, `economy.MAX_GOLD` 일치)로 클램프하며(레거시 `v1–v3` 누락 시 `0`), `discovered_settlements`는 `_sanitize_str_list(..., allow_set=plan.settlement_by_id)`로 길이(`<= 64`)·중복·현재 시드 유효 거점 ID만 허용합니다. `restore_snapshot()`은 복원 `player.hp <= 0.0`이면 `sim.mode = GameMode.DEAD`(생존 시 `GameMode.PLAYING`)와 일시 거점/포탈/안전지대 상태(`active_chest_id`, `active_settlement_id`, `_portal_cooldown`, `_safe_zone_toast_cd`, `_raid_sheltered_in_safe_zone` 야간 유지, `_last_safe_zone_id`)를 복원하고 활성 보스를 안전지대 외곽으로 강제 재배치(`repel_monster_out_of_safe_zone(..., extra_margin=2.0)`)합니다. 또한 `world/chunk.py:ensure_chunk()`는 `settlement_plan.is_protected_block()` 보호 블록을 덮어쓰려는 변조 `world_delta.json` 엔트리를 무시합니다(`SEC-F008`).
- **거점 · 상점 경제 · 포탈 · 안전지대 입력 경계 (`v0.7.0`, `world/settlements.py`, `game/economy.py`, `game/settlements_runtime.py`, `game/bosses.py`, `game/defense.py`, `render/{world_renderer,entity_renderer,hud}.py`)**:
  - **상점 거래 검증 (`game/economy.py`)**: `MAX_GOLD = 1_000_000_000`, `MAX_TRADE_QTY = 999`, `_MAX_SHOP_COORD = 1e7`; `_validate_qty()`에서 `bool`/비정수/`<= 0`/`> 999`를 거부하고 `_safe_gold()`에서 `bool`/비정수/`< 0`/`> MAX_GOLD`를 정규화합니다. `SHOP_BUY_PRICES`(22종)·`SELL_PRICES`(73종)·`PROTECTED_ITEMS`(보스 증표·제단 6종) 엄격 허용 목록과 장비 슬롯 판매 제외 및 `player.hp > 0.0` 가드를 적용하며, 인벤토리 만석 시 핫바/배낭 스냅샷 원자적 롤백(`toast.inv_full`), 골드 상한 도달·초과 시(`cur_gold >= MAX_GOLD or cur_gold + revenue > MAX_GOLD`) 아이템 소실 없이 `toast.gold_limit` 거부를 강제합니다. 거래는 도시 상점 근접(`SHOP_INTERACT_RADIUS = 5.0`, `SHOP_INTERACT_MAX_DY = 3.0`) 또는 열린 `SHOP` 모달의 해당 도시 안전지대 내부에서만 허용합니다.
  - **포탈 · 여관 · 안전지대 · 캐시 격리 (`game/settlements_runtime.py`, `world/settlements.py`, `game/simulation.py`, `game/lifestyle.py`, `game/bosses.py`, `game/defense.py`, `game/landmarks.py`, `game/transport.py`, `render/{world_renderer,entity_renderer,hud}.py`)**: `settlement_id` 비문자열/공백/미등록/여관(`has_portal=False`)/동일 목적지를 거부하고, 원격 호출 차단(`PORTAL_INTERACT_RADIUS = 4.8` 또는 열린 `PORTAL` 모달 안전지대 검증)·`PORTAL_COOLDOWN_SEC = 1.5` 스팸 방지·`_MAX_SETTLEMENT_COORD = 1e7`/`_MAX_ENTITY_COORD = 1e7`/`_MAX_DEFENSE_COORD = 1e7`/`_MAX_VEHICLE_COORD = 1e7`로 비유한/`bool`/`10**400` 좌표 오버플로우 및 `±1.5e308` 비유한 거리를 차단합니다. `simulation.py:_in_reach()`는 `_is_valid_block_xyz()`로 `bool` 제외 엄격 bounded `int` 블록 좌표만 허용해 `float` 튜플에 의한 보호 우회 및 `Chunk.get()` `TypeError`를 차단하며, 거점/다리/환영 이정표 보호 셀(`is_protected_block`)은 일반 블록과 구조물(`place_structure`) 배치를 모두 차단합니다. `rest_at_inn()`, `teleport_to_portal()`, `teleport_to_waypoint()`, `shop_buy()`, `shop_sell()`은 모두 비수치·`bool`·`hp <= 0`·`NaN` 호출을 거부하고, `find_nearby_facility`/`find_nearest_settlement_interactable`/`update_landmark_discovery`는 양의 유한 실수 `max_dist`/`radius` 및 `Y` `1e7` 상한을 강제하며, `use_summon_item()`/`summon_boss()`·`_near_settlement_hearth()`(수직 `|dy| <= 4.0`)·직접 호출 전투/방어 헬퍼도 비유한/`10**400`/`1e308` 입력을 fail-closed 처리합니다. `world/settlements.py`는 `_parse_finite_float()`/`_parse_strict_int()` 및 `type(generator) is WorldGenerator` 캐시 격리로 스푸핑 생성기 캐시 오염을 차단하며, 2D 선분-원 교차 검사로 투사체 안전지대 터널링을 막습니다. `world_renderer.py`/`entity_renderer.py`/`hud.py`는 적대적 `facility_id`/`sim.npcs`/언해시어블 ID/비유한 좌표/`bool` 골드/`>4,300`자리 정수(`10**5000`)·`MAX_GOLD` 클램프/`±1e308` 미니맵 뺄셈에 대해 예외 없이 fail-closed 처리합니다.
- **미니맵 델타 검증 (`render/hud.py`)**: `_CANON_INT_RE = re.compile(r"\A-?(?:0|[1-9][0-9]*)\Z")` 기반 정규 키·소유권·높이·반경(`±51`)·유효 `BlockId` 검사.
- **절차적 에셋 캐시 자가 검증, 심볼릭 링크 차단 (`SEC-F006`) 및 순수 PIL 마스크**:
  - `render/atlas.py`: `_reject_symlink_atlas_path()`로 `.cache/`·`voxel_atlas.png`의 심볼릭 링크를 사전 거부하고 `is_relative_to()` 경계를 확인하며, 임시 파일은 `tempfile.NamedTemporaryFile(..., delete=False)`(`O_CREAT | O_EXCL` 독점 생성) 후 `os.replace()`로 원자적 교체합니다. `ATLAS_VERSION=3` (`32×32×2` = `256×256` RGBA, `25,110` bytes) 메타(`vf_atlas_version`), PNG `_IEND_TRAILER` CRC 확인, `PIL.Image.verify()`, 포맷/모드/`256×256` 크기 검증, `DecompressionBombError`/`IndexError` 방어. `build_radial_shadow_image`/`build_vignette_image`는 크기/RGB 경계를 클램프해 순수 `PIL.Image`로 메모리 생성합니다.
  - `audio/synth.py`: `_reject_symlink_cache_dir()`/`_reject_symlink_cache_file()`로 `.cache/`·`.cache/audio/`·각 `.wav`·`.synth_version`의 심볼릭 링크를 사전 거부하고 `is_relative_to()` 경계를 확인하며, 임시 파일은 `tempfile.NamedTemporaryFile(..., delete=False)`(`O_CREAT | O_EXCL` 독점 생성) 후 `os.replace()`로 교체합니다. `SYNTH_VERSION=3` 및 `.synth_version` 마커(멀티바 BGM 루프 6종 + SFX 23종, 인프로세스 결정론적 WAV 바이트 캐시), `_is_valid_wav()`(모노·16-bit·`22050 Hz`·`nframes >= 101`·정확한 PCM 길이) 손상 시 자동 재생성.
- **물리 · 셰이더 · VFX · 카메라 · 비네트 Fail-Closed 경계 (`v0.6.0`+)**:
  - `world/physics.py` & `game/{simulation,combat,bosses,transport,lifestyle,defense}.py`: `_is_finite_num` `OverflowError` 차단, `PhysicsCue` 큐 틱당 `MAX_PHYSICS_CUES_PER_TICK=64` 상한 및 비유한/`bool`/`str`/`bytes`/공백 `kind` 차단, 이중 `NaN` 앵커·초대형 좌표(`>1e7`)·오염 탈것·`NaN` HP/0 HP 재생·적대적 직접 `dt`·`normalize_2d`/`aim_velocity_3d` 오버플로우 방어. 모든 G2 운동학 필드는 비직렬화(transient)로 유지해 세이브 공격 표면을 넓히지 않으며, `export_snapshot`은 비유한 스탯을 안전 기본값으로 폴백(`allow_nan=False`)하고 `restore_snapshot`은 일시 물리 상태·큐를 초기화합니다.
  - `render/shaders.py`: 유니폼 값 타입 허용 목록(비어 있지 않은 문자열 이름 및 유한 스칼라·벡터·튜플 값 검증), `update_world_shader_inputs` 단축/비시퀀스/`None` 폴백, `10**400` `OverflowError` 차단, float32 `[0.0, 1e6]` 클램프, GLSL 130 `pow(max(..., 1e-5), exp)` `0.0` 방어, `DirectionalLight(shadows=True)`/`lit_with_shadows_shader` 영구 배제.
  - `render/{world_renderer,entity_renderer,mesh_builders,vfx,hud}.py` 및 `app.py`: `NaN`/`±Inf`/`±1e308`/`10**400`/`10**5000`(`>4,300`자리 정수)/`bool`/`str`/`bytes`/언해시어블 ID·`sim.world is None`·초경량/부분 스텁 입력에 대해 예외 없이 유한 범위로 클램프하고(HUD `_safe_gold_value` `[0, 1_000_000_000]`·`_safe_int_value` 상한·`base_attack + w_atk` 및 XP 비율 방어·미니맵 `±1e308` 뺄셈 가드, `world_renderer.py` `_clamp_world_coord` Panda3D float32 `[-1e6, 1e6]` 클램프, 전 모달 `_click_kw()` Ursina 8.3 호환) 고정 파티클·입자 풀 상한(`MAX_PARTICLES=120`, `MAX_FLOAT_TEXTS=24`, 바이옴 입자 `36`, 불씨 `12`)을 강제합니다.
- **한글/비-ASCII 경로 안전화**: `render/world_renderer.py`, `render/audio_player.py`, `app.py`(스크린샷 캡처) 모두 Panda3D `Filename.fromOsSpecific()` 사용.

---

## 4. 코드 실행 금지 및 정적 검증
- `src/` 전체 금지 항목: `__import__`, `exec`, `eval`, `pickle`, `_pickle`, `cPickle`, `marshal`, `shelve`, `runpy`, `numpy`, 동적 `builtins`/`sys.modules`/`importlib` 우회.
- 헤드리스 엔진 격리: `core/`, `data/`, `world/`, `game/`, `audio/` 내 `ursina`, `panda3d`, `direct` import `0`건. `render/{shaders,mesh_builders,vfx}.py`는 최상위 엔진 import를 두지 않으며 `app.py`/`hud.py`에서 직접 import하지 않습니다.
- 자동 검증 테스트:
  - `tests/e2e/test_contracts_and_security.py`, `tests/e2e/test_gfx_phys_tier2.py`, `tests/e2e/test_settlement_tier2.py` (AST 기반 보안·격리·적대적 입력·비직렬화·하드코딩 한글 오염 스캔)
  - `tests/e2e/test_content_integrity.py` (`EventKind` 커버리지, `tr()`/i18n 정합성, 레시피 보존)
  - `tests/test_audit_regressions.py` (`SEC-F001~F004`, `IMP-F009`), `tests/test_windows_packaging.py` (`SEC-F005` 회전 로그·심링크 거부·Actions SHA 핀닝), `tests/test_turn4_audit_regressions.py` (`SEC-F006` `atlas.py`/`synth.py`/`SaveStore.__init__` 심볼릭 링크 거부 및 Turn 4 회귀), `tests/test_turn5_audit_regressions.py` (Turn 5 회귀), `tests/test_turn7_audit_regressions.py` (Turn 7 Windows 10 카메라·BGM·성능 회귀), `tests/test_turn8_audit_regressions.py` (`SEC-F007` 및 Turn 8 실실행 종합 회귀)
  - `tests/test_m5_app_integration.py`, `tests/test_g1_physics_and_mesher.py`~`tests/test_g5_camera_hud_smoke.py`, `tests/test_gfx_phys_tier5_hardening.py`, `tests/test_s1_settlements_worldgen.py`, `tests/test_s2_gameplay_economy_safezone.py`, `tests/test_s3_render_settlements_npcs.py`, `tests/test_s4_hud_modals_app_smoke.py`, `tests/test_settlement_tier5_hardening.py` (저장 실패 토스트 비노출, `--no-save`, `MessageBoxW` 예외 원문 비노출, 물리/셰이더/VFX/카메라/비네트/영속성/상점/포탈/안전지대/거점 렌더·HUD 적대적 입력·실엔진 Ursina 8.3 `on_click`·`10**5000`/`±1e308`/float32 클램프 방어)

---

## 5. 알려진 한계 및 잔여 리스크
1. **3파일 순차 `os.replace()` OS 창**: 개별 파일은 `fsync` + 원자적 교체되지만, 3개 파일(`meta.json`, `player.json`, `world_delta.json`)을 순차 교체하는 극단적 전원 차단 순간에는 파일 간 불일치가 발생할 수 있습니다(OS 디렉터리 트랜잭션 미사용).
2. **`O_NOFOLLOW` / 하드링크 검사 미적용**: 심볼릭 링크는 `is_symlink()`로 사전 차단하지만, TOCTOU 경합을 더 줄이는 POSIX `O_NOFOLLOW`나 하드링크 수 검사는 아직 적용하지 않았습니다.
3. **비보스 습격자 영속화 미포함**: `WorldSnapshot` v3는 `day_night_state`(습격 진행 플래그·피해 기록)와 소환 보스는 보존하지만, 비보스 일반 습격자 개체 목록은 저장하지 않습니다.
4. **비정규 좌표 직접 호출 범위**: `world/chunk.py` `ensure_chunk`의 정규 ASCII `pos_str` 검증 및 `core/math_utils.py` `floor_div_mod`의 정확한 `divmod` 분기는 해소 완료되었으며, `world/generator.py`의 `math.hypot(wx, wz)`를 초대형 비정상 좌표로 직접 호출하는 경로는 세이브 상한(`_MAX_COORD_ABS`) 및 정상 게임플레이 외부 영역으로 남아 있습니다.
5. **물리 Windows 환경 수동 검증 대기**: 본 검증은 Linux 환경에서 수행되었으며, 실제 Windows `.exe`의 `windows-latest` OpenGL 1.1 제약 및 실기기 GPU/OpenAL/`malgun.ttf` 실행은 사용자 환경/CI 실측 확인이 필요합니다.

---

## 6. 취약점 제보 안내
공개 저장소(<https://github.com/Yupkidangju/voxel_frontier>)의 **GitHub Security Advisories** 또는 **Issues**를 통해 제보해 주세요. 보안상 민감한 문제는 공개 이슈 대신 비공개 Security Advisory 이용을 권장합니다. 재현 시 세이브/로그 파일에 포함된 개인 사용자 경로가 노출되지 않도록 마스킹해 주세요.
