from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, HTTPException

from .errors import StarNetError
from .models import EventRecord, RunAction, RunCreate, RunRecord, RunStatus
from .service import compile_artifacts

app = FastAPI(title="StarNet Controller", version="0.2.0")
_runs: dict[str, RunRecord] = {}
_events: defaultdict[str, list[EventRecord]] = defaultdict(list)
_lock = Lock()


@app.post("/v1/runs", response_model=RunRecord, status_code=201)
def create_run(request: RunCreate) -> RunRecord:
    if not request.dry_run:
        raise HTTPException(501, "live execution is not implemented in v0.1")
    run_id = uuid4().hex
    record = RunRecord(id=run_id, scenario_path=request.scenario_path, status=RunStatus.CREATED)
    with _lock:
        _runs[run_id] = record
    try:
        artifacts = compile_artifacts(Path(request.scenario_path), Path("generated/runs") / run_id)
        record.status = RunStatus.DRY_RUN_COMPLETE
        record.trace_path = str(artifacts["trace_path"])
        record.topology_path = str(artifacts["topology_path"])
    except (OSError, ValueError, StarNetError) as error:
        record.status = RunStatus.FAILED
        record.error = str(error)
    _append_event(run_id, {"action": "run_created", "status": record.status})
    return record


@app.get("/v1/runs/{run_id}", response_model=RunRecord)
def get_run(run_id: str) -> RunRecord:
    if run_id not in _runs:
        raise HTTPException(404, "run not found")
    return _runs[run_id]


@app.post("/v1/runs/{run_id}/actions", response_model=EventRecord, status_code=202)
def submit_action(run_id: str, request: RunAction) -> EventRecord:
    if run_id not in _runs:
        raise HTTPException(404, "run not found")
    return _append_event(run_id, request.model_dump())


@app.get("/v1/runs/{run_id}/events", response_model=list[EventRecord])
def get_events(run_id: str) -> list[EventRecord]:
    if run_id not in _runs:
        raise HTTPException(404, "run not found")
    return list(_events[run_id])


def _append_event(run_id: str, event: dict) -> EventRecord:
    with _lock:
        record = EventRecord(sequence=len(_events[run_id]), run_id=run_id, event=event)
        _events[run_id].append(record)
    return record
