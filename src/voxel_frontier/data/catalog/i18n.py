"""번역(i18n) 테이블 로딩 및 포맷 헬퍼.

Spec: docs/design/v0.8.0_expansion_spec.md §2.1
Invariant: 본 모듈은 ursina / panda3d / numpy 를 import 하지 않는다.
"""

from __future__ import annotations

import json
from pathlib import Path
import re


_I18N_CACHE: dict[str, str] | None = None
_LANG_RE = re.compile(r"\A[a-zA-Z0-9_-]{2,16}\Z")


def load_i18n(lang: str = "ko") -> dict[str, str]:
    global _I18N_CACHE
    if not isinstance(lang, str) or not _LANG_RE.fullmatch(lang):
        raise ValueError(f"유효하지 않은 언어 코드: {lang!r}")
    if _I18N_CACHE is not None and lang == "ko":
        return _I18N_CACHE
    i18n_root = (Path(__file__).resolve().parent.parent / "i18n").resolve()
    raw_path = i18n_root / f"{lang}.json"
    if raw_path.is_symlink():
        raise ValueError(f"심볼릭 링크 언어 파일은 허용되지 않습니다: {lang!r}")
    path = raw_path.resolve()
    if path.parent != i18n_root or not path.is_relative_to(i18n_root):
        raise ValueError(f"허용된 i18n 디렉터리 외부 경로: {lang!r}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if lang == "ko":
        _I18N_CACHE = data
    return data


def tr(key: str, **kwargs: object) -> str:
    table = load_i18n("ko")
    text = table.get(key, key)
    return text.format(**kwargs) if kwargs else text
