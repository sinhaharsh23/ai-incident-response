"""Disposable local service for exercising health monitoring."""

import asyncio
import os
import secrets
from collections import deque
from enum import StrEnum
from threading import Lock
from uuid import uuid4

from incident_response.storage import timestamp

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Demo service")


@app.middleware("http")
async def protect_demo_controls(request: Request, call_next):
    if os.environ.get("DEMO_REQUIRE_AUTH") == "1" and request.url.path.startswith("/demo/"):
        expected = os.environ.get("DEMO_REMEDIATION_TOKEN")
        supplied = request.headers.get("X-Demo-Token", "")
        if not expected or len(expected) < 32:
            return JSONResponse({"detail": "Demo authentication is not configured"}, status_code=503)
        if not secrets.compare_digest(supplied.encode(), expected.encode()):
            return JSONResponse({"detail": "Demo authentication required"}, status_code=403)
    return await call_next(request)


class Scenario(StrEnum):
    HEALTHY = "healthy"
    DEPENDENCY = "dependency_failure"
    RESOURCE = "resource_pressure"
    SLOW = "slow_response"


class DemoState(BaseModel):
    healthy: bool = True
    delay_ms: int = Field(default=0, ge=0, le=5000)
    scenario: Scenario = Scenario.HEALTHY


state = DemoState()
recent_logs: deque[dict] = deque(maxlen=100)
log_lock = Lock()


def log_event(message: str) -> None:
    with log_lock:
        recent_logs.append({"event_id": str(uuid4()), "message": message, "recorded_at": timestamp()})


async def simulated_dependency() -> None:
    """Stand in for an upstream request that exceeds its deadline."""
    await asyncio.sleep(0.1)


@app.get("/health")
async def health(response: Response) -> dict[str, str]:
    current = state
    await asyncio.sleep(current.delay_ms / 1000)
    if current.scenario == Scenario.DEPENDENCY:
        try:
            await asyncio.wait_for(simulated_dependency(), timeout=0.05)
        except TimeoutError:
            response.status_code = 503
            return {"status": "dependency timeout"}
    if not current.healthy or current.scenario == Scenario.RESOURCE:
        response.status_code = 503
        return {"status": "unhealthy"}
    return {"status": "ok"}


@app.post("/demo/state")
def set_state(request: DemoState) -> DemoState:
    global state
    state = request
    log_event(f"Demo state changed: healthy={state.healthy}, delay_ms={state.delay_ms}")
    return state


class ScenarioRequest(BaseModel):
    scenario: Scenario


@app.post("/demo/scenario")
def set_scenario(request: ScenarioRequest) -> DemoState:
    global state
    if request.scenario == Scenario.DEPENDENCY:
        state = DemoState(healthy=False, scenario=request.scenario)
        log_event("Dependency timed out in simulated upstream request")
    elif request.scenario == Scenario.RESOURCE:
        state = DemoState(healthy=False, scenario=request.scenario)
        log_event("Worker reported out of memory in simulated workload")
    elif request.scenario == Scenario.SLOW:
        state = DemoState(delay_ms=1300, scenario=request.scenario)
        log_event("Slow response in simulated workload")
    else:
        state = DemoState()
        log_event("Demo service restored to healthy scenario")
    return state


@app.post("/demo/reset")
def reset_demo(x_demo_token: str | None = Header(default=None)) -> DemoState:
    expected = os.environ.get("DEMO_REMEDIATION_TOKEN")
    if not expected or not x_demo_token or not secrets.compare_digest(expected, x_demo_token):
        raise HTTPException(status_code=403, detail="Demo reset is disabled or unauthorized")
    global state
    state = DemoState()
    log_event("Demo service reset")
    return state


@app.get("/demo/logs")
def logs() -> list[dict]:
    with log_lock:
        return list(recent_logs)
