"""시뮬레이션과 렌더러/오디오/UI 사이의 이벤트 계약.

Spec: spec.md §11 GameEvent, designs.md §6 데이터 연결
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class GameEvent:
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)


def make_event(kind: str, /, **payload: Any) -> GameEvent:
    return GameEvent(kind=kind, payload=payload)
