from __future__ import annotations

from pathlib import Path

import pytest

from ai_repo_scout.audit import AuditLog


def test_jsonl_audit_records_path_inputs_outputs_status(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "audit.jsonl"
    log = AuditLog(path=log_path)
    log.record("discovery", status="pass", path="/tmp/x", inputs={"a": 1}, outputs={"b": 2})
    log.record("ranking", status="fail", detail="boom", dry_run=False)
    records = AuditLog.read(log_path)
    assert len(records) == 2
    first = records[0]
    assert first["step"] == "discovery"
    assert first["path"] == "/tmp/x"
    assert first["inputs"] == {"a": 1}
    assert first["outputs"] == {"b": 2}
    assert first["status"] == "pass"
    assert first["dry_run"] is True
    assert first["timestamp_utc"].endswith("Z")
    assert first["timestamp_pt"].endswith(("-08:00", "-07:00"))
    assert records[1]["seq"] == 2
    assert records[1]["dry_run"] is False


def test_invalid_status_rejected() -> None:
    with pytest.raises(ValueError):
        AuditLog().record("x", status="maybe")


def test_memory_only_log_writes_nothing(tmp_path: Path) -> None:
    log = AuditLog()
    log.record("x", status="skip")
    assert len(log.records) == 1
    assert list(tmp_path.iterdir()) == []
