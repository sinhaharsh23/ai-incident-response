"""HTTP entry point for the incident response service."""

import os
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from incident_response.log_collection import LogBatch
from incident_response.operator_routes import install_operator_routes
from incident_response.detection import Observation, detect
from incident_response.storage import IncidentStore
from incident_response.investigation import InvestigationStore, configured_model, investigate
from incident_response.remediation import RemediationStore, execute_reset

app = FastAPI(title="Incident Response Platform", version="0.3.0")
install_operator_routes(app)


@lru_cache
def get_store() -> IncidentStore:
    path = Path(os.environ.get("INCIDENT_DB_PATH", "data/incidents.sqlite3"))
    return IncidentStore(path)


class ObservationRequest(BaseModel):
    service: str = Field(min_length=1, max_length=120)
    healthy: bool
    latency_ms: float = Field(ge=0, allow_inf_nan=False)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/observations")
def assess(request: ObservationRequest, store: IncidentStore = Depends(get_store)) -> dict:
    try:
        observation = Observation(**request.model_dump())
        finding = detect(observation)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    incident = store.record(finding, latency_ms=observation.latency_ms) if finding else None
    return {
        "finding": asdict(finding) if finding else None,
        "incident": asdict(incident) if incident else None,
    }


@app.get("/incidents")
def list_incidents(store: IncidentStore = Depends(get_store)) -> list[dict]:
    return [asdict(incident) for incident in store.list()]


@app.get("/incidents/{incident_id}")
def get_incident(incident_id: str, store: IncidentStore = Depends(get_store)) -> dict:
    incident = store.get(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return asdict(incident)


@app.post("/incidents/{incident_id}/resolve")
def resolve_incident(incident_id: str, store: IncidentStore = Depends(get_store)) -> dict:
    incident = store.resolve(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return asdict(incident)


def get_remediation_store(store: IncidentStore = Depends(get_store)) -> RemediationStore:
    return RemediationStore(store)


@app.post("/incidents/{incident_id}/remediations")
def propose_remediation(incident_id: str, store: RemediationStore = Depends(get_remediation_store)) -> dict:
    try:
        return asdict(store.propose(incident_id))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/remediations/{item_id}/approve")
def approve_remediation(item_id: str, store: RemediationStore = Depends(get_remediation_store)) -> dict:
    try:
        return asdict(store.transition(item_id, "pending", "approved", "Operator approved demo reset"))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/remediations/{item_id}/execute")
def run_remediation(item_id: str, store: RemediationStore = Depends(get_remediation_store)) -> dict:
    try:
        return asdict(execute_reset(store, item_id))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/remediations/{item_id}/events")
def remediation_events(item_id: str, store: RemediationStore = Depends(get_remediation_store)) -> list[dict]:
    events = store.events(item_id)
    if not events:
        raise HTTPException(status_code=404, detail="Remediation not found")
    return events


def get_investigation_store(store: IncidentStore = Depends(get_store)) -> InvestigationStore:
    return InvestigationStore(store)


@app.post("/incidents/{incident_id}/investigations")
def run_investigation(
    incident_id: str, store: InvestigationStore = Depends(get_investigation_store)
) -> dict:
    try:
        return investigate(store, incident_id, model=configured_model())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/incidents/{incident_id}/investigations/latest")
def latest_investigation(
    incident_id: str, store: InvestigationStore = Depends(get_investigation_store)
) -> dict:
    result = store.latest(incident_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return result


class LogEvidenceRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


@app.post("/incidents/{incident_id}/evidence")
def add_log_evidence(
    incident_id: str, request: LogEvidenceRequest,
    store: InvestigationStore = Depends(get_investigation_store),
) -> dict:
    try:
        return store.add_log(incident_id, request.message)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/incidents/{incident_id}/collected-logs")
def ingest_collected_logs(
    incident_id: str, events: LogBatch,
    store: InvestigationStore = Depends(get_investigation_store),
) -> dict:
    try:
        count = store.collect_logs(incident_id, [event.model_dump() for event in events])
        return {"inserted": count}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
