"""Approval and execution of a single, local-only demo recovery action."""

import json
import os
from contextlib import closing
from dataclasses import dataclass
from urllib.request import Request, urlopen
from uuid import uuid4

from incident_response.collector import probe
from incident_response.storage import IncidentStore, timestamp

DEMO_SERVICE = "demo-service"
DEMO_URL = "http://127.0.0.1:8001"


def demo_url() -> str:
    # Only these two deployment targets are supported.
    if os.environ.get("INCIDENT_COMPOSE_DEMO") == "1":
        return "http://demo-service:8001"
    return DEMO_URL
ACTION = "reset_demo_service"
MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class Remediation:
    id: str
    incident_id: str
    action: str
    status: str
    created_at: str
    updated_at: str
    detail: str


class RemediationStore:
    def __init__(self, incidents: IncidentStore) -> None:
        self.incidents = incidents
        with closing(incidents._connect()) as connection, connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS remediations (
                    id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL REFERENCES incidents(id),
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_remediation
                ON remediations(incident_id)
                WHERE status IN ('pending', 'approved', 'running');
                CREATE TABLE IF NOT EXISTS remediation_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    remediation_id TEXT NOT NULL REFERENCES remediations(id),
                    status TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
            """)

    def propose(self, incident_id: str) -> Remediation:
        with closing(self.incidents._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            incident = connection.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            if incident is None:
                raise LookupError("Incident not found")
            if incident["service"] != DEMO_SERVICE or incident["status"] != "open" or incident["reason"] != "Health check failed":
                raise ValueError("Only open demo health failures can be remediated")
            existing = connection.execute(
                "SELECT * FROM remediations WHERE incident_id = ? "
                "AND status IN ('pending', 'approved', 'running')", (incident_id,)
            ).fetchone()
            if existing:
                return Remediation(**dict(existing))
            attempts = connection.execute(
                "SELECT COUNT(*) FROM remediations WHERE incident_id = ? "
                "AND status IN ('running', 'succeeded', 'failed')", (incident_id,)
            ).fetchone()[0]
            if attempts >= MAX_ATTEMPTS:
                raise ValueError("Remediation attempt limit reached")
            now = timestamp()
            item = Remediation(str(uuid4()), incident_id, ACTION, "pending", now, now,
                               "Awaiting operator approval")
            connection.execute(
                "INSERT INTO remediations VALUES (?, ?, ?, ?, ?, ?, ?)",
                (item.id, item.incident_id, item.action, item.status,
                 item.created_at, item.updated_at, item.detail),
            )
            self._event(connection, item.id, item.status, now, item.detail)
            return item

    @staticmethod
    def _event(connection, item_id: str, status: str, now: str, detail: str) -> None:
        connection.execute(
            "INSERT INTO remediation_events(remediation_id, status, recorded_at, detail) "
            "VALUES (?, ?, ?, ?)", (item_id, status, now, detail),
        )

    def transition(self, item_id: str, expected: str, status: str, detail: str) -> Remediation:
        with closing(self.incidents._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM remediations WHERE id = ?", (item_id,)
            ).fetchone()
            if row is None:
                raise LookupError("Remediation not found")
            if row["status"] != expected:
                raise ValueError(f"Remediation must be {expected}")
            if status == "running":
                incident = connection.execute(
                    "SELECT status FROM incidents WHERE id = ?", (row["incident_id"],)
                ).fetchone()
                if incident["status"] != "open":
                    raise ValueError("Incident is no longer open")
            now = timestamp()
            connection.execute(
                "UPDATE remediations SET status = ?, updated_at = ?, detail = ? WHERE id = ?",
                (status, now, detail, item_id),
            )
            self._event(connection, item_id, status, now, detail)
            updated = connection.execute(
                "SELECT * FROM remediations WHERE id = ?", (item_id,)
            ).fetchone()
            return Remediation(**dict(updated))

    def events(self, item_id: str) -> list[dict]:
        with closing(self.incidents._connect()) as connection:
            rows = connection.execute(
                "SELECT status, recorded_at, detail FROM remediation_events "
                "WHERE remediation_id = ? ORDER BY id", (item_id,)
            ).fetchall()
            return [dict(row) for row in rows]


def execute_reset(store: RemediationStore, item_id: str) -> Remediation:
    token = os.environ.get("DEMO_REMEDIATION_TOKEN")
    if not token:
        raise ValueError("Demo remediation is disabled until a token is configured")
    store.transition(item_id, "approved", "running", "Executing restricted demo reset")
    target = demo_url()
    request = Request(
        target + "/demo/reset",
        data=json.dumps({}).encode(),
        headers={"Content-Type": "application/json", "X-Demo-Token": token},
        method="POST",
    )
    try:
        with urlopen(request, timeout=5) as response:
            response.read()
        observation = probe(DEMO_SERVICE, target + "/health", 3)
        if not observation.healthy:
            return store.transition(item_id, "running", "failed", "Health verification failed")
    except (OSError, ValueError):
        return store.transition(item_id, "running", "failed", "Demo reset request failed")
    return store.transition(item_id, "running", "succeeded", "Demo health check passed")
