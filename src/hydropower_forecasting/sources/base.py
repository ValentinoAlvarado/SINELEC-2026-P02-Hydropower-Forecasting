"""Common interface and provenance contract for external data sources."""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from pathlib import Path

@dataclass(frozen=True)
class AcquisitionWindow:
    start: date
    end: date
    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("Acquisition window end precedes start")

class DataSource(ABC):
    """Strategy interface: each source owns transport, raw persistence and provenance."""
    source_id: str
    def __init__(self, raw_dir: str | Path) -> None:
        self.raw_dir = Path(raw_dir)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
    @abstractmethod
    def acquire(self, window: AcquisitionWindow) -> dict:
        """Acquire one bounded window and return its machine-readable manifest."""
