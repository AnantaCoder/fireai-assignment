"""Common alert shape. Every detector returns a list of Alerts.

An alert that names the column, what it observed and what it expected explains
itself; `explain_score` counts how many of those three it provides (0-3), which
is how we measure "how clearly each alert explains itself".
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Alert:
    problem: str                 # 'a'..'l'
    family: str                  # 'rule' | 'stat' | 'llm'
    message: str
    rows: list[int] = field(default_factory=list)   # empty = batch-level alert
    column: str | None = None
    observed: str | None = None
    expected: str | None = None

    @property
    def explain_score(self) -> int:
        return sum(bool(x) for x in (self.column, self.observed, self.expected))


def _has(df, *cols) -> bool:
    """True if the batch has all these columns (a detector skips itself otherwise)."""
    return all(c in df.columns for c in cols)
