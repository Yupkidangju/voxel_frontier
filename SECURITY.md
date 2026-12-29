# 복셀 프론티어 (Voxel Frontier) — 보안 정책 및 경계 명세 (`SECURITY.md`)

> 문서 버전: `0.7.1` + `v0.8.0` `[Unreleased]` (Phases 1~4 구현·검증 완료, `schema_version=4` · Opt-in `.glb` 경계 반영) | 기준 문서: `spec.md` §17, `DESIGN_DECISIONS.md`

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

### 2.3 다국어 리소스 로더 (`src/voxel_frontier/data/catalog/i18n.py`)
- `_LANG_RE = re.compile(r"\A[a-zA-Z0-9_-]{2,16}\Z")`로 `lang` 검증(`fullmatch()` + `\A...\Z`로 후행 개행 원천 차단).
- `load_i18n(lang)`에서 `i18n_root = (Path(__file__).resolve().parent.parent / "i18n").resolve()` 기준으로 `raw_path.is_symlink()` 거부 및 `path.parent == i18n_root` / `path.is_relative_to(i18n_root)` 경계 검증 수행.

### 2.4 Opt-in `.glb` 모델 로더 및 외부 변환 도구 (`render/model_loader.py`, `tools/import_glb.py`, `data/models/registry.json`)
- **기본 빈 레지스트리 & `src/` 격리**: 배포 번들 `src/voxel_frontier/data/models/registry.json`은 초기값 `{"schema_version": 1, "models": {}}`(번들 `.glb` `0`건)을 유지해 런타임 외부 에셋 공격 표면을 0으로 닫으며, `tools/import_glb.py`는 `src/` 외부 개발 도구로 격리됩니다(`src/` 내 `numpy` 영구 금지 유지).
- **경로·심볼릭 링크·SHA-256 무결성 (`render/model_loader.py`)**:
  - `role in ("player", "monster", "npc")` 및 `id` 엄격 정규식 `\A[a-z0-9_]{1,48}\Z`, `key == f"{role}:{id}"` 일치 검증.
  - `models_dir`, `registry.json`, 대상 `.glb`/`albedo_128.png`/`manifest.json` 및 모든 중간 디렉터리의 `is_symlink()` 거부, 절대 경로/`..`/`\\`/`\x00` 차단, `resolved.is_relative_to(models_dir.resolve())` 경계 강제.
  - `entry["sha256"]` 64자리 16진 형식 및 실제 파일 SHA-256 일치 검증; 불일치·손상·예외 시 키당 1회 경고 로그 후 `None`을 반환해 절차적 모델로 무해 폴백합니다. `--self-check`가 `validate_model_registry()`를 실행해 변조 레지스트리를 종료 코드 `1`로 차단합니다.
- **변환 CLI 경계 (`tools/import_glb.py`)**: GLB 2.0 12바이트 헤더(`glTF`, `version == 2`), 청크 4바이트 정렬, 입력 크기 상한 `512 MB`, `bufferView`/`accessor` 바이트 범위 검증, 심볼릭 링크/경로 탈출 차단, 선택 Blender 백엔드 호출 시 리스트 인자 `subprocess.run`만 사용(`shell=False`, `eval`/`exec`/`pickle`/`__import__` 미사용).

---

## 3. 역직렬화 · 입력 · 캐시 무결성
- **코어 수치 정규화 (`core/types.py`, `game/entities.py`, `game/inventory.py`, `game/status.py` — `SEC-F007` + `v0.8.0`)**:
  - `_finite_float()`: `bool` 거부, `OverflowError` 포착, `math.isfinite()` 강제.
  - `_safe_int()`: `bool`/`None`/비유한 `float` 거부, `OverflowError` 포착.
  - `MAX_DAY_NUMBER = 1_000_000`.
  - `CropState.from_dict`: `0 <= y < WORLD_HEIGHT`, 유효 6종 `crop_id`(`VALID_CROP_IDS`), `growth` 기반 `stage` 일관 정규화.
  - `StatusEffectInstance.from_dict` / `status.sanitize_status_map()`: 9종 허용 `StatusEffectId` 외 키, `bool`/음수/`NaN`/`Inf`/`remaining <= 0`/`stacks <= 0` 엔트리를 전량 거부·정제합니다.
  - `VehicleEntity.from_dict` / `GravestoneEntity.from_dict`: 빈 문자열·공백·비문자열 ID 거부.
  - `InventoryState` (`INVENTORY_SIZE=54`, `CHEST_SIZE=36`, 7슬롯 `EquipmentMap`): `add_item`/`remove_item`/`consume_slot` `bool`·비정수·`<= 0` 수량 거부, 레거시 `"armor" → "body"` 안전 이관.
- **청크 델타 및 좌표 정수 검증 (`world/chunk.py:sanitize_world_deltas`/`ensure_chunk`, `game/save_store.py:load_world`, `core/math_utils.py:floor_div_mod`)**: 로드·초기화·내보내기 전 구간에서 비-`dict` 버킷 무시, `_CANON_INT_RE` 기반 정규 ASCII 청크/좌표 키 검증(`_MAX_CANON_INT_LEN=300`, `_MAX_WORLD_COORD=10_000_000`), `bool` 제외 엄격 정수 `BlockId`(`0..39`), `1 <= wy < WORLD_HEIGHT`, 청크 소유권(`key_cx == cx and key_cz == cz`) 검증, `int` 입력에 대한 정확한 `divmod` 분기(`10**400` `OverflowError` 및 IEEE-754 경계 오차 차단).
- **스냅샷 상한 검증 & `v1~v3 → v4` 마이그레이션 (`game/persistence.py`, `world/chunk.py`, `CURRENT_SCHEMA_VERSION = 4`)**: `_MAX_DROP_TTL=180.0`, `_MAX_BUFF_MULT=5.0`, `_MAX_BUFF_TIMER=3600.0`, `_MAX_SKILL_CD=600.0`, `_MAX_COORD_ABS=10_000_000`, `_MAX_STRUCT_HP=1_000_000`, `_MAX_LEVEL=1_000`, `_MAX_COUNTER=1_000_000_000`, `_MAX_BASE_STAT=100_000`, `_MAX_ID_LEN=64`, 중복 `struct_id` 및 고아 `chests` 키 정리. `v4` 확장 필드인 `unlocked_skills`/`equipped_skills`(4슬롯 검증), `status_effects`(`sanitize_status_map`), `defeated_midbosses`/`defeated_rare_bosses`(문자열 집합 상한 검증), `elite_camps`(최대 `256`개, 유한 좌표 `<= 1e7` 정제)를 적대적 입력으로부터 안전 정제하며, 구버전 `v1~v3` 세이브 로드 시 가방(`27→54`)·보관함(`18→36`) 패딩, `armor→body`, 기본 3스킬 해금을 무손실 이관합니다. `world/chunk.py:ensure_chunk()`는 `settlement_plan.is_protected_block()` 보호 블록을 덮어쓰려는 변조 `world_delta.json` 엔트리를 무시합니다(`SEC-F008`).
- **거점 · 상점 경제(`380`아이템 제로-차익거래) · 포탈 · 안전지대 입력 경계 (`world/settlements.py`, `game/economy.py`, `game/settlements_runtime.py`, `game/bosses.py`, `game/defense.py`, `render/{world_renderer,entity_renderer,hud}.py`)**:
  - **상점 거래 검증 (`game/economy.py`)**: `MAX_GOLD = 1_000_000_000`, `MAX_TRADE_QTY = 999`, `_MAX_SHOP_COORD = 1e7`; `SHOP_BUY_PRICES`(22종)·`SELL_PRICES`(374종)·`PROTECTED_ITEMS`(보스 증표·제단 6종) 엄격 분할(`374 + 6 = 380 == len(ITEMS)`) 및 `verify_zero_arbitrage()`(`Fraction` Bellman-Ford 285레시피·380아이템·40블록 차익 `0`건, 중앙 마진 `1.2800`), 장착 7슬롯 판매 제외·`player.hp > 0.0` 가드·만석 원자적 롤백·`MAX_GOLD` 초과 판매 거부 강제.
  - **포탈 · 여관 · 안전지대 · 캐시 격리**: 14점 안전지대 봉쇄(스킬 `is_offensive` 분기·레어보스 미끼 안전지대 차단 포함), 원격 호출/스팸/`1e7` 좌표/엄격 정수 `_in_reach` 검증, `type(generator) is WorldGenerator` 캐시 격리, 2D 선분-원 투사체 터널링 차단, `hud.py`/`world_renderer.py`/`entity_renderer.py` 적대적 수치(`10**5000`, `±1e308`, float32 `[-1e6, 1e6]`) fail-closed 처리.
- **미니맵 델타 검증 (`render/hud.py`)**: `_CANON_INT_RE = re.compile(r"\A-?(?:0|[1-9][0-9]*)\Z")` 기반 정규 키·소유권·높이·반경(`±51`)·유효 `BlockId`(`0..39`) 검사.
- **절차적 에셋 캐시 자가 검증, 심볼릭 링크 차단 (`SEC-F006`) 및 순수 PIL 마스크**:
  - `render/atlas.py`: `_reject_symlink_atlas_path()`로 `.cache/`·`voxel_atlas.png`의 심볼릭 링크를 사전 거부하고 `is_relative_to()` 경계를 확인하며, 임시 파일은 `tempfile.NamedTemporaryFile(..., delete=False)`(`O_CREAT | O_EXCL`) 후 `os.replace()`로 원자적 교체합니다. `ATLAS_VERSION=4` (`8×8` 타일, `32×32×2` = `512×512` RGBA PNG) 메타(`vf_atlas_version`), PNG `_IEND_TRAILER` CRC 확인, `PIL.Image.verify()`, 포맷/모드/`512×512` 크기 검증. `build_character_texture_128`/`build_radial_shadow_image`/`build_vignette_image`는 순수 `PIL.Image`로 메모리 생성(캐시 상한 `128`).
  - `audio/synth.py`: `_reject_symlink_cache_dir()`/`_reject_symlink_cache_file()`로 심볼릭 링크를 사전 거부하고 `SYNTH_VERSION=3` `29` WAV 손상 시 자동 재생성.
- **물리 · 셰이더 · VFX · 카메라 · 비네트 Fail-Closed 경계 (`v0.6.0`+)**:
  - `world/physics.py` & `game/*`: `_is_finite_num` `OverflowError` 차단, `PhysicsCue` 큐 틱당 `64` 상한, `MAX_ACTIVE_MOBS = 36` 하드 캡, 미로드 청크 `ensure_chunk` 금지(`is_chunk_loaded_at`/`*_if_loaded`).
  - `render/shaders.py`: 유니폼 값 타입 허용 목록, float32 `[0.0, 1e6]` 클램프, GLSL 130 `pow(max(..., 1e-5), exp)` 방어, `DirectionalLight(shadows=True)`/`lit_with_shadows_shader` 영구 배제.
  - `render/{world_renderer,entity_renderer,mesh_builders,vfx,hud,model_loader}.py` 및 `app.py`: 적대적 입력 fail-closed, 전 모달 `_click_kw()` Ursina 8.3 호환, 고정 파티클·입자 풀 상한(`MAX_PARTICLES=120`, `MAX_FLOAT_TEXTS=24`, 바이옴 입자 `36`, 불씨 `12`).
- **한글/비-ASCII 경로 안전화**: `render/world_renderer.py`, `render/audio_player.py`, `render/model_loader.py`, `app.py`(스크린샷 캡처) 모두 Panda3D `Filename.fromOsSpecific()` 사용.

---

## 4. 코드 실행 금지 및 정적 검증
- `src/` 전체 금지 항목: `__import__`, `exec`, `eval`, `pickle`, `_pickle`, `cPickle`, `marshal`, `shelve`, `runpy`, `numpy`, 동적 `builtins`/`sys.modules`/`importlib` 우회.
- 헤드리스 엔진 격리: `core/`, `data/`, `world/`, `game/`, `audio/` 내 `ursina`, `panda3d`, `direct` import `0`건. `render/{shaders,mesh_builders,vfx,model_loader}.py`는 최상위 엔진 import를 두지 않으며 `app.py`/`hud.py` 최상위에서 직접 import하지 않습니다.
- 자동 검증 테스트:
  - `tests/e2e/test_contracts_and_security.py`, `tests/e2e/test_gfx_phys_tier2.py`, `tests/e2e/test_settlement_tier2.py` (AST 기반 보안·격리·적대적 입력·비직렬화·하드코딩 한글 오염 스캔)
  - `tests/e2e/test_content_integrity.py` (`EventKind` 커버리지, `tr()`/i18n 정합성, `380`아이템·`285`레시피 보존)
  - `tests/test_audit_regressions.py` (`SEC-F001~F004`, `IMP-F009`), `tests/test_windows_packaging.py` (`SEC-F005`), `tests/test_turn4_audit_regressions.py` (`SEC-F006`), `tests/test_turn5_audit_regressions.py`, `tests/test_turn7_audit_regressions.py`, `tests/test_turn8_audit_regressions.py` (`SEC-F007`), `tests/test_turn9_audit_regressions.py` (`SEC-F008`)
  - `tests/test_v080_phase1.py`, `tests/test_v080_phase2.py`, `tests/test_glb_pipeline.py`, `tests/test_v080_phase4_hud.py` (`schema_version=4` 마이그레이션, `elite_camps` `256` 상한·`status_effects` 정제, `380`아이템 Bellman-Ford 제로-차익거래, `tools/import_glb.py` 및 `model_loader.py` 심볼릭 링크/경계/SHA-256/빈 레지스트리 검증, HUD `_click_kw()` 및 정상 프레임 `0`회 쓰기 검증)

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
