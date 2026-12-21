"""Bounded log transfer for explicitly configured local demo services."""

import json
from datetime import datetime
from typing import Annotated
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from pydantic import BaseModel, Field, field_validator

MAX_LOG_BYTES = 128_000


class LogEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=120)
    recorded_at: str = Field(min_length=1, max_length=40)
    message: str = Field(min_length=1, max_length=1000)

    @field_validator("recorded_at")
    @classmethod
    def validate_timestamp(cls, value: str) -> str:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError("Timestamp must include a timezone")
        from datetime import UTC
        return parsed.astimezone(UTC).isoformat()


LogBatch = Annotated[list[LogEvent], Field(max_length=100)]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_logs(log_url: str, timeout: float, demo_token: str | None = None) -> list[dict]:
    from pydantic import TypeAdapter

    if demo_token:
        allowed = {
            "http://127.0.0.1:8001/demo/logs",
            "http://localhost:8001/demo/logs",
            "http://demo-service:8001/demo/logs",
        }
        if log_url not in allowed:
            raise ValueError("Authenticated demo logs require an approved local URL")
        request = Request(log_url, headers={"X-Demo-Token": demo_token})
        response_context = build_opener(NoRedirect).open(request, timeout=timeout)
    else:
        response_context = urlopen(log_url, timeout=timeout)
    with response_context as response:
        body = response.read(MAX_LOG_BYTES + 1)
    if len(body) > MAX_LOG_BYTES:
        raise ValueError("Log response exceeds size limit")
    events = TypeAdapter(LogBatch).validate_json(body)
    return [event.model_dump() for event in events]


def send_logs(incident_id: str, events: list[dict], api_url: str, timeout: float,
              token: str | None) -> None:
    if not events:
        return
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(
        api_url.rstrip("/") + f"/incidents/{incident_id}/collected-logs",
        data=json.dumps(events).encode(), headers=headers, method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        response.read()
