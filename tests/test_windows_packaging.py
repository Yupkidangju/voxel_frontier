"""Windows 데스크톱 패키징(PyInstaller) 및 GitHub Actions CI/CD 설정 검증 테스트."""

from __future__ import annotations

import importlib
import logging
from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

from voxel_frontier.core.config import resolve_runtime_root


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_resolve_runtime_root_skips_dev_checkout_when_frozen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.delenv("VOXEL_FRONTIER_HOME", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    assert resolve_runtime_root() == tmp_path / "LocalAppData" / "voxel_frontier"


def test_configure_logging_writes_file_without_stderr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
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
    app_mod = importlib.import_module("voxel_frontier.app")

    monkeypatch.setattr(sys, "stderr", None)
    root_logger = logging.getLogger()
    old_handlers = list(root_logger.handlers)
    try:
        log_path = app_mod._configure_logging(tmp_path)
        assert log_path == tmp_path / "logs" / "voxel_frontier.log"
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


def test_windows_packaging_files_and_workflow_contract():
    entry = REPO_ROOT / "packaging" / "pyinstaller_entry.py"
    spec = REPO_ROOT / "voxel_frontier.spec"
    wf = REPO_ROOT / ".github" / "workflows" / "windows-release.yml"
    assert entry.is_file()
    assert spec.is_file()
    assert wf.is_file()

    spec_text = spec.read_text(encoding="utf-8")
    assert '"ursina"' in spec_text and '"panda3d"' in spec_text and '"gltf"' in spec_text
    assert "data" in spec_text and "i18n" in spec_text
    assert "upx=False" in spec_text
    assert "upx=True" not in spec_text

    wf_text = wf.read_text(encoding="utf-8")
    for token in (
        "windows-latest",
        "pyinstaller --noconfirm --clean voxel_frontier.spec",
        "VoxelFrontier.exe",
        "ko.json",
        "Compress-Archive",
        "gh release create",
        "contents: write",
        'tags: ["v*.*.*"]',
    ):
        assert token in wf_text
