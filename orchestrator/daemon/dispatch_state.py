"""Dispatch state tracking for proxy visibility (ADR-024)."""
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from .atomic_write import atomic_write_json

DISPATCH_STATE_FILE = ".claude/worker-state/daemon-dispatch.json"


@dataclass
class DispatchState:
    """Current dispatch state written before proxy call."""

    task_id: str
    phase: str
    proxy: str
    started_at: float = field(default_factory=time.time)
    timeout_at: Optional[float] = None
    status: str = "in_flight"

    def save(self, path: str = DISPATCH_STATE_FILE) -> None:
        """Save state atomically."""
        atomic_write_json(path, asdict(self))

    @classmethod
    def clear(cls, path: str = DISPATCH_STATE_FILE) -> None:
        """Clear dispatch state (call completed)."""
        data = {"task_id": None, "status": "idle", "cleared_at": time.time()}
        atomic_write_json(path, data)

    @classmethod
    def load(cls, path: str = DISPATCH_STATE_FILE) -> Optional["DispatchState"]:
        """Load current dispatch state if exists."""
        p = Path(path)
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text())
            if data.get("status") == "idle":
                return None
            return cls(
                **{k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            )
        except (json.JSONDecodeError, TypeError, KeyError):
            return None
