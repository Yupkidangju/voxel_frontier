"""PyInstaller Windows 데스크톱 앱 실행 엔트리포인트."""

from __future__ import annotations

from voxel_frontier.app import main


if __name__ == "__main__":
    raise SystemExit(main())
