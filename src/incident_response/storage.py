"""Local SQLite storage for detected incidents."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from incident_response.detection import Finding, Severity


@dataclass(frozen=True)
class Incident:
    id: str
    service: str
    severity: Severity
    reason: str
    status: str
    occurrences: int
    first_seen: str
    last_seen: str
    resolved_at: str | None


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


class IncidentStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection, connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY,
                    service TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('open', 'resolved')),
                    occurrences INTEGER NOT NULL,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE TABLE IF NOT EXISTS incident_observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id TEXT NOT NULL REFERENCES incidents(id),
                    recorded_at TEXT NOT NULL,
                    latency_ms REAL NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident_per_finding
                ON incidents(service, severity, reason) WHERE status = 'open';
            """)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _incident(row: sqlite3.Row) -> Incident:
        values = dict(row)
        values["severity"] = Severity(values["severity"])
        return Incident(**values)

    def record(self, finding: Finding, *, latency_ms: float | None = None) -> Incident:
        now = timestamp()
        with closing(self._connect()) as connection, connection:
            # Serialize the lookup and write so simultaneous reports deduplicate.
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT id FROM incidents WHERE service = ? AND severity = ? "
                "AND reason = ? AND status = 'open'",
                (finding.service, finding.severity, finding.reason),
            ).fetchone()
            if row:
                incident_id = row["id"]
                connection.execute(
                    "UPDATE incidents SET occurrences = occurrences + 1, last_seen = ? WHERE id = ?",
                    (now, incident_id),
                )
            else:
                incident_id = str(uuid4())
                connection.execute(
                    "INSERT INTO incidents VALUES (?, ?, ?, ?, 'open', 1, ?, ?, NULL)",
                    (incident_id, finding.service, finding.severity, finding.reason, now, now),
                )
            if latency_ms is not None:
                if not 0 <= latency_ms < float("inf"):
                    raise ValueError("Latency must be finite and non-negative")
                connection.execute(
                    "INSERT INTO incident_observations(incident_id, recorded_at, latency_ms) "
                    "VALUES (?, ?, ?)", (incident_id, now, latency_ms),
                )
                connection.execute(
                    "DELETE FROM incident_observations WHERE incident_id = ? AND id NOT IN "
                    "(SELECT id FROM incident_observations WHERE incident_id = ? ORDER BY id DESC LIMIT 100)",
                    (incident_id, incident_id),
                )
            row = connection.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            return self._incident(row)

    def get(self, incident_id: str) -> Incident | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            return self._incident(row) if row else None

    def list(self) -> list[Incident]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM incidents ORDER BY last_seen DESC, id"
            ).fetchall()
            return [self._incident(row) for row in rows]

    def resolve(self, incident_id: str) -> Incident | None:
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "UPDATE incidents SET status = 'resolved', resolved_at = ? "
                "WHERE id = ? AND status = 'open'",
                (timestamp(), incident_id),
            )
            row = connection.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            return self._incident(row) if row else None
