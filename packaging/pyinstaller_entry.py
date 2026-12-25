"""PyInstaller Windows 데스크톱 앱 실행 엔트리포인트.

서드파티(ursina/panda3d) import 전에 표준 스트림 보정과 초기 파일 로깅을 먼저 설정해,
console=False(runw.exe) 환경에서 import 단계 오류가 유실되지 않도록 보장한다.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys


_APP_DIR_NAME = "voxel_frontier"
_LOG_MAX_BYTES = 2_000_000
_LOG_BACKUP_COUNT = 3


def _ensure_frozen_stdio() -> None:
    """PyInstaller 창 모드(console=False)에서 None인 표준 스트림을 devnull로 대체한다."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def _resolve_bootstrap_runtime_root() -> Path:
    """voxel_frontier 패키지 import 실패 전에도 동작하는 최소 런타임 루트 해석기."""
    env_home = os.environ.get("VOXEL_FRONTIER_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()

    if not getattr(sys, "frozen", False):
        repo_root = Path(__file__).resolve().parents[1]
        if (repo_root / "spec.md").is_file():
            return repo_root

    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            return Path(local_app) / _APP_DIR_NAME
        return Path.home() / "AppData" / "Local" / _APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / _APP_DIR_NAME
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg:
        return Path(xdg) / _APP_DIR_NAME
    return Path.home() / ".local" / "share" / _APP_DIR_NAME


def _configure_bootstrap_logging(runtime_root: Path, *, enable_stream: bool) -> Path | None:
    """심볼릭 링크·경계 검사가 적용된 회전 파일 로거를 부트스트랩 단계에서 구성한다."""
    handlers: list[logging.Handler] = []
    if enable_stream and sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))

    log_path: Path | None = None
    try:
        root_resolved = runtime_root.resolve()
        log_dir = runtime_root / "logs"
        if not log_dir.is_symlink():
            log_dir.mkdir(parents=True, exist_ok=True)
            log_dir_resolved = log_dir.resolve()
            if log_dir_resolved.is_relative_to(root_resolved):
                candidate = log_dir / "voxel_frontier.log"
                if (
                    not candidate.is_symlink()
                    and candidate.resolve().parent == log_dir_resolved
                    and candidate.resolve().is_relative_to(root_resolved)
                ):
                    handlers.append(
                        RotatingFileHandler(
                            candidate,
                            maxBytes=_LOG_MAX_BYTES,
                            backupCount=_LOG_BACKUP_COUNT,
                            encoding="utf-8",
                        )
                    )
                    log_path = candidate
    except OSError:
        log_path = None

    if not handlers:
        handlers.append(logging.NullHandler())

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    return log_path


def _show_bootstrap_error_dialog(exc: BaseException, log_path: Path | None) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        log_hint = str(log_path) if log_path is not None else "logs/voxel_frontier.log"
        message = (
            "복셀 프론티어 시작 중 오류가 발생했습니다.\n\n"
            f"원인: {type(exc).__name__}\n"
            f"로그 파일: {log_hint}"
        )
        ctypes.windll.user32.MessageBoxW(0, message, "복셀 프론티어", 0x10)
    except Exception:  # noqa: BLE001
        logging.getLogger("voxel_frontier.bootstrap").debug("초기 오류 대화상자 표시 실패", exc_info=True)


def run_entry(argv: list[str] | None = None) -> int:
    has_stderr = (
        sys.stderr is not None
        and not getattr(sys.stderr, "closed", False)
        and getattr(sys.stderr, "name", "") != os.devnull
    )
    if getattr(sys, "frozen", False):
        _ensure_frozen_stdio()
    runtime_root = _resolve_bootstrap_runtime_root()
    log_path = _configure_bootstrap_logging(runtime_root, enable_stream=has_stderr)
    args = sys.argv[1:] if argv is None else argv
    non_interactive = any(
        a == "--smoke-frames" or a.startswith("--smoke-frames=") or a == "--self-check"
        for a in args
    )

    try:
        from voxel_frontier.app import main

        return main(argv)
    except Exception as exc:
        logging.getLogger("voxel_frontier.bootstrap").exception("초기 기동 중 치명적 오류가 발생했습니다.")
        for handler in logging.getLogger().handlers:
            try:
                handler.flush()
            except OSError:
                pass
        if getattr(sys, "frozen", False):
            if sys.platform == "win32" and not non_interactive:
                _show_bootstrap_error_dialog(exc, log_path)
            return 1
        raise


if __name__ == "__main__":
    raise SystemExit(run_entry())
