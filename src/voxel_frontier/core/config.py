"""런타임 데이터 경로 중앙 해석 모듈 (VOXEL_FRONTIER_HOME / 개발 루트 / OS 사용자 데이터 경로).

Spec: spec.md §6, §12
"""

from __future__ import annotations

import os
from pathlib import Path
import sys


APP_DIR_NAME = "voxel_frontier"


def resolve_runtime_root(override: Path | str | None = None) -> Path:
    """세이브 및 캐시를 저장할 런타임 루트 디렉터리를 결정한다.

    우선순위:
      1. 명시적 override 인자
      2. VOXEL_FRONTIER_HOME 환경변수
      3. 개발 체크아웃 루트 (spec.md 존재 시)
      4. OS 표준 사용자 데이터 디렉터리
    """
    if override is not None:
        return Path(override).expanduser().resolve()

    env_home = os.environ.get("VOXEL_FRONTIER_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()

    if not getattr(sys, "frozen", False):
        repo_root = Path(__file__).resolve().parents[3]
        if (repo_root / "spec.md").is_file():
            return repo_root

    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            return Path(local_app) / APP_DIR_NAME
        return Path.home() / "AppData" / "Local" / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg:
        return Path(xdg) / APP_DIR_NAME
    return Path.home() / ".local" / "share" / APP_DIR_NAME
