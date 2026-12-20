"""JSONL trajectory/audit logger.

Every record captures the actual step, path, inputs, outputs, pass/fail status and a
UTC timestamp plus the Pacific-time rendering, so a run can be replayed and checked.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
VALID_STATUSES: frozenset[str] = frozenset({"pass", "fail", "skip", "blocked", "planned"})


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso_utc(moment: datetime | None = None) -> str:
    stamp = (moment or utc_now()).astimezone(UTC).replace(microsecond=0).isoformat()
    return stamp.replace("+00:00", "Z")


def iso_pacific(moment: datetime | None = None) -> str:
    return (moment or utc_now()).astimezone(PACIFIC).replace(microsecond=0).isoformat()


@dataclass
class AuditLog:
    """Append-only JSONL audit log. When ``path`` is None records are kept in memory only."""

    path: Path | None = None
    run_id: str = field(default_factory=lambda: utc_now().strftime("%Y%m%dT%H%M%SZ"))
    records: list[dict[str, Any]] = field(default_factory=list)

    def record(
        self,
        step: str,
        *,
        status: str,
        path: str | Path | None = None,
        inputs: dict[str, Any] | None = None,
        outputs: dict[str, Any] | None = None,
        dry_run: bool = True,
        detail: str = "",
    ) -> dict[str, Any]:
        if status not in VALID_STATUSES:
            raise ValueError(f"invalid audit status: {status}")
        now = utc_now()
        entry: dict[str, Any] = {
            "run_id": self.run_id,
            "seq": len(self.records) + 1,
            "timestamp_utc": iso_utc(now),
            "timestamp_pt": iso_pacific(now),
            "step": step,
            "path": str(path) if path is not None else None,
            "inputs": inputs or {},
            "outputs": outputs or {},
            "status": status,
            "dry_run": dry_run,
            "detail": detail,
        }
        self.records.append(entry)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, sort_keys=True, default=str) + "\n")
        return entry

    @staticmethod
    def read(path: str | Path) -> list[dict[str, Any]]:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]
