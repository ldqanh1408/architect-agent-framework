"""Core aggregation engine and configuration loader."""

from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(frozen=True)
class SeriesReport:
    count: int
    total: float


def load_config(path: Path) -> dict[str, object]:
    return dict(json.loads(path.read_text(encoding="utf-8")))


class MetricEngine:
    def summarize(self, values: list[float]) -> SeriesReport:
        return SeriesReport(count=len(values), total=sum(values))
