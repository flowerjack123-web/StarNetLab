from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RunStatus(StrEnum):
    CREATED = "created"
    COMPILED = "compiled"
    DRY_RUN_COMPLETE = "dry_run_complete"
    FAILED = "failed"


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_path: str
    dry_run: bool = True


class RunAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    target: str
    params: dict[str, Any] = Field(default_factory=dict)


class RunRecord(BaseModel):
    id: str
    scenario_path: str
    status: RunStatus
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    trace_path: str | None = None
    topology_path: str | None = None
    error: str | None = None


class EventRecord(BaseModel):
    sequence: int
    run_id: str
    event: dict[str, Any]
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
