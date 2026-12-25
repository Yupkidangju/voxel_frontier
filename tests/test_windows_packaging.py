"""Windows 데스크톱 패키징(PyInstaller) 및 GitHub Actions CI/CD 설정 검증 테스트."""

from __future__ import annotations

import importlib
import importlib.util
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
from unittest.mock import MagicMock

import pytest

from voxel_frontier.core.config import resolve_runtime_root


REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_stubbed_app(monkeypatch: pytest.MonkeyPatch):
    stub_mods = {
        "ursina": MagicMock(),
        "panda3d": MagicMock(),
        "panda3d.core": MagicMock(),
        "voxel_frontier.render.atlas": MagicMock(),
        "voxel_frontier.render.audio_player": MagicMock(),
        "voxel_frontier.render.entity_renderer": MagicMock(),
        "voxel_frontier.render.hud": MagicMock(),
        "voxel_frontier.render.ui_theme": MagicMock(),
        "voxel_frontier.render.world_renderer": MagicMock(),
    }
    for mod_name, mod_obj in stub_mods.items():
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)
    monkeypatch.delitem(sys.modules, "voxel_frontier.app", raising=False)
    return importlib.import_module("voxel_frontier.app")


def test_resolve_runtime_root_skips_dev_checkout_when_frozen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.delenv("VOXEL_FRONTIER_HOME", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    assert resolve_runtime_root() == tmp_path / "LocalAppData" / "voxel_frontier"


def test_configure_logging_writes_rotating_file_without_stderr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    app_mod = _load_stubbed_app(monkeypatch)
    monkeypatch.setattr(sys, "stderr", None)
    root_logger = logging.getLogger()
    old_handlers = list(root_logger.handlers)
    try:
        log_path = app_mod._configure_logging(tmp_path)
        assert log_path == tmp_path / "logs" / "voxel_frontier.log"
        rot_handlers = [h for h in root_logger.handlers if isinstance(h, RotatingFileHandler)]
        assert len(rot_handlers) == 1
        assert rot_handlers[0].maxBytes == 2_000_000
        assert rot_handlers[0].backupCount == 3
        app_mod.logger.info("windows-log-check")
        for h in root_logger.handlers:
            h.flush()
        assert log_path.is_file()
        assert "windows-log-check" in log_path.read_text(encoding="utf-8")
    finally:
        for h in list(root_logger.handlers):
            if h not in old_handlers:
                h.close()
        root_logger.handlers = old_handlers


def test_configure_logging_rejects_symlink_dir_and_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    app_mod = _load_stubbed_app(monkeypatch)
    root_logger = logging.getLogger()
    old_handlers = list(root_logger.handlers)
    try:
        # 심볼릭 링크 logs/ 디렉터리 거부
        outside_dir = tmp_path / "outside_dir"
        outside_dir.mkdir()
        root_dir_link = tmp_path / "rt_dir_link"
        root_dir_link.mkdir()
        (root_dir_link / "logs").symlink_to(outside_dir, target_is_directory=True)
        assert app_mod._configure_logging(root_dir_link, enable_stream=False) is None
        assert list(outside_dir.iterdir()) == []

        # 심볼릭 링크 voxel_frontier.log 파일 거부
        outside_file = tmp_path / "outside.log"
        outside_file.write_text("orig", encoding="utf-8")
        root_file_link = tmp_path / "rt_file_link"
        (root_file_link / "logs").mkdir(parents=True)
        (root_file_link / "logs" / "voxel_frontier.log").symlink_to(outside_file)
        assert app_mod._configure_logging(root_file_link, enable_stream=False) is None
        app_mod.logger.error("must-not-escape")
        assert outside_file.read_text(encoding="utf-8") == "orig"
    finally:
        for h in list(root_logger.handlers):
            if h not in old_handlers:
                h.close()
        root_logger.handlers = old_handlers


def test_pyinstaller_entry_guards_stdio_and_logs_import_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    entry_path = REPO_ROOT / "packaging" / "pyinstaller_entry.py"
    spec = importlib.util.spec_from_file_location("vf_pyinstaller_entry_test", entry_path)
    assert spec is not None and spec.loader is not None
    entry_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry_mod)

    # 모듈 임포트 시점에 voxel_frontier.app이 아직 로드되지 않아야 함
    monkeypatch.delitem(sys.modules, "voxel_frontier.app", raising=False)
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    # from voxel_frontier.app import main 시 ImportError 유발 (None 등록)
    monkeypatch.setitem(sys.modules, "voxel_frontier.app", None)  # type: ignore[arg-type]

    root_logger = logging.getLogger()
    old_handlers = list(root_logger.handlers)
    try:
        rc = entry_mod.run_entry(["--self-check"])
        assert rc == 1
        assert sys.stdout is not None
        assert sys.stderr is not None
        log_file = tmp_path / "logs" / "voxel_frontier.log"
        assert log_file.is_file()
        content = log_file.read_text(encoding="utf-8")
        assert "초기 기동 중 치명적 오류가 발생했습니다." in content
    finally:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None and not stream.closed and getattr(stream, "name", "") == os.devnull:
                stream.close()
        for h in list(root_logger.handlers):
            if h not in old_handlers:
                h.close()
        root_logger.handlers = old_handlers


def test_app_self_check_passes_headlessly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("VOXEL_FRONTIER_HOME", str(tmp_path))
    monkeypatch.setitem(sys.modules, "pyperclip", MagicMock())
    monkeypatch.setitem(sys.modules, "screeninfo", MagicMock())
    monkeypatch.setitem(sys.modules, "PIL", MagicMock())
    app_mod = _load_stubbed_app(monkeypatch)

    def _fake_atlas(path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"PNGDATA")
        return path

    def _fake_audio(out_dir: Path) -> dict[str, Path]:
        out_dir.mkdir(parents=True, exist_ok=True)
        wav = out_dir / "swing.wav"
        wav.write_bytes(b"RIFFWAVE")
        return {"swing": wav}

    monkeypatch.setattr(app_mod, "ensure_voxel_atlas", _fake_atlas)
    monkeypatch.setattr(app_mod, "ensure_audio_assets", _fake_audio)

    root_logger = logging.getLogger()
    old_handlers = list(root_logger.handlers)
    try:
        rc = app_mod.main(["--self-check"])
        assert rc == 0
        assert not (tmp_path / "saves").exists()
        log_file = tmp_path / "logs" / "voxel_frontier.log"
        assert log_file.is_file()
        assert "self-check OK" in log_file.read_text(encoding="utf-8")
    finally:
        for h in list(root_logger.handlers):
            if h not in old_handlers:
                h.close()
        root_logger.handlers = old_handlers


def test_windows_packaging_files_and_workflow_contract():
    entry = REPO_ROOT / "packaging" / "pyinstaller_entry.py"
    spec = REPO_ROOT / "voxel_frontier.spec"
    wf = REPO_ROOT / ".github" / "workflows" / "windows-release.yml"
    assert entry.is_file()
    assert spec.is_file()
    assert wf.is_file()

    entry_text = entry.read_text(encoding="utf-8")
    assert entry_text.index("_ensure_frozen_stdio()") < entry_text.index("from voxel_frontier.app import main")
    assert entry_text.index("_configure_bootstrap_logging(") < entry_text.index("from voxel_frontier.app import main")

    spec_text = spec.read_text(encoding="utf-8")
    assert '"ursina"' in spec_text and '"panda3d"' in spec_text and '"gltf"' in spec_text
    assert "data" in spec_text and "i18n" in spec_text
    assert "upx=False" in spec_text
    assert "upx=True" not in spec_text

    wf_text = wf.read_text(encoding="utf-8")
    for token in (
        "windows-latest",
        "python -m compileall -q src tests packaging",
        "pyinstaller --noconfirm --clean voxel_frontier.spec",
        "VoxelFrontier.exe",
        "--self-check",
        "self-check OK",
        "voxel_frontier.log",
        "ko.json",
        'Compress-Archive -Path "dist/VoxelFrontier"',
        '$env:REF_NAME -ne "v$pkgVer"',
        "gh release create",
        "contents: write",
        'tags: ["v*.*.*"]',
    ):
        assert token in wf_text

    # 모든 uses: 참조가 40자리 전체 커밋 SHA로 핀닝되어야 함 (가변 태그 금지)
    uses_lines = [line.strip() for line in wf_text.splitlines() if line.strip().startswith("uses:")]
    assert len(uses_lines) >= 8
    for line in uses_lines:
        assert re.match(r"^uses:\s+[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}(\s+#.*)?$", line), (
            f"Unpinned action reference: {line}"
        )
