"""Evidence-based incident summaries, with optional local model assistance."""

import json
import logging
import os
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timedelta
from uuid import uuid4

from pydantic import BaseModel, Field

from incident_response.storage import IncidentStore, timestamp

logger = logging.getLogger(__name__)
OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MAX_RESPONSE_BYTES = 64_000


class InvestigationStore:
    def __init__(self, incidents: IncidentStore) -> None:
        self.incidents = incidents
        with closing(incidents._connect()) as connection, connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS incident_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id TEXT NOT NULL REFERENCES incidents(id),
                    recorded_at TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS collected_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id TEXT NOT NULL REFERENCES incidents(id),
                    event_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    message TEXT NOT NULL,
                    UNIQUE(incident_id, event_id)
                );
                CREATE TABLE IF NOT EXISTS investigations (
                    id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL REFERENCES incidents(id),
                    created_at TEXT NOT NULL,
                    result_json TEXT NOT NULL
                )
            """)

    def add_log(self, incident_id: str, message: str) -> dict:
        if not message.strip() or len(message) > 1000:
            raise ValueError("Log message must contain 1–1000 characters")
        with closing(self.incidents._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if not connection.execute(
                "SELECT 1 FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone():
                raise LookupError("Incident not found")
            now = timestamp()
            cursor = connection.execute(
                "INSERT INTO incident_logs(incident_id, recorded_at, message) VALUES (?, ?, ?)",
                (incident_id, now, message),
            )
            connection.execute(
                "DELETE FROM incident_logs WHERE incident_id = ? AND id NOT IN "
                "(SELECT id FROM incident_logs WHERE incident_id = ? ORDER BY id DESC LIMIT 100)",
                (incident_id, incident_id),
            )
            return {"id": cursor.lastrowid, "recorded_at": now, "message": message}

    def collect_logs(self, incident_id: str, events: list[dict]) -> int:
        with closing(self.incidents._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            incident = connection.execute(
                "SELECT first_seen FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            if incident is None:
                raise LookupError("Incident not found")
            earliest = datetime.fromisoformat(incident["first_seen"]) - timedelta(seconds=60)
            inserted = 0
            for event in events:
                if datetime.fromisoformat(event["recorded_at"]) < earliest:
                    continue
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO collected_logs(incident_id, event_id, recorded_at, message) "
                    "VALUES (?, ?, ?, ?)",
                    (incident_id, event["event_id"], event["recorded_at"], event["message"]),
                )
                inserted += cursor.rowcount
            connection.execute(
                "DELETE FROM collected_logs WHERE incident_id = ? AND id NOT IN "
                "(SELECT id FROM collected_logs WHERE incident_id = ? ORDER BY id DESC LIMIT 100)",
                (incident_id, incident_id),
            )
            return inserted

    def evidence(self, incident_id: str) -> list[dict]:
        incident = self.incidents.get(incident_id)
        if incident is None:
            raise LookupError("Incident not found")
        with closing(self.incidents._connect()) as connection:
            rows = connection.execute(
                "SELECT recorded_at, latency_ms FROM incident_observations "
                "WHERE incident_id = ? ORDER BY id DESC LIMIT 10", (incident_id,)
            ).fetchall()
            logs = connection.execute(
                "SELECT recorded_at, message FROM ("
                "SELECT recorded_at, message FROM incident_logs WHERE incident_id = ? UNION ALL "
                "SELECT recorded_at, message FROM collected_logs WHERE incident_id = ?"
                ") ORDER BY recorded_at DESC LIMIT 10", (incident_id, incident_id)
            ).fetchall()
        items = [
            {"id": "E1", "source": "incident", "data": asdict(incident)},
            *[
                {"id": f"E{index}", "source": "observation", "data": dict(row)}
                for index, row in enumerate(rows, start=2)
            ],
        ]
        for row in logs:
            items.append({"id": f"E{len(items) + 1}", "source": "log", "data": dict(row)})
        return items

    def save(self, incident_id: str, result: dict) -> dict:
        record = {"id": str(uuid4()), "incident_id": incident_id,
                  "created_at": timestamp(), **result}
        with closing(self.incidents._connect()) as connection, connection:
            connection.execute(
                "INSERT INTO investigations VALUES (?, ?, ?, ?)",
                (record["id"], incident_id, record["created_at"], json.dumps(record)),
            )
        return record

    def latest(self, incident_id: str) -> dict | None:
        with closing(self.incidents._connect()) as connection:
            row = connection.execute(
                "SELECT result_json FROM investigations WHERE incident_id = ? "
                "ORDER BY rowid DESC LIMIT 1", (incident_id,)
            ).fetchone()
        return json.loads(row["result_json"]) if row else None


def describe_evidence(item: dict) -> dict:
    """Render recorded facts without inventing trends or baselines."""
    data = item["data"]
    if item["source"] == "incident":
        text = (f"{data['service']}: {data['reason']}. Severity: {data['severity']}. "
                f"Reported {data['occurrences']} time(s).")
    elif item["source"] == "observation":
        text = f"Observation at {data['recorded_at']}: {data['latency_ms']:.2f} ms."
    elif item["source"] == "log":
        text = f"Log at {data['recorded_at']}: {data['message']}"
    else:
        raise ValueError("Unsupported evidence source")
    return {"text": text, "evidence_ids": [item["id"]]}


def investigate(store: InvestigationStore, incident_id: str, *, model: str | None = None) -> dict:
    from incident_response.evaluation import Diagnosis, baseline, classify_model, demo_log_fallback

    evidence = store.evidence(incident_id)
    diagnosis = baseline(evidence)
    source = "rules"
    diagnosis_source = "baseline"
    model_category = None
    note = "Root cause has not been established from these observations."
    if model:
        try:
            diagnosis = classify_model(evidence, model)
            source = "ollama"
            diagnosis_source = "ollama"
            model_category = diagnosis.category
            if diagnosis.category == Diagnosis.UNKNOWN:
                signal = demo_log_fallback(evidence)
                if signal:
                    diagnosis = signal
                    diagnosis_source = "demo_log_rule"
                    note = "Explicit demo log signal used because the model returned unknown. " + note
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Local diagnosis unavailable or invalid", exc_info=True)
            note = "Local diagnosis unavailable or invalid. " + note

    # Always include the incident, then render the selected evidence directly.
    by_id = {item["id"]: item for item in evidence}
    selected_ids = list(dict.fromkeys(["E1", *diagnosis.evidence_ids]))[:5]
    claims = [describe_evidence(by_id[item_id]) for item_id in selected_ids if item_id in by_id]
    return store.save(incident_id, {
        "diagnosis": {**diagnosis.model_dump(), "source": diagnosis_source,
                      "model_category": model_category},
        "source": source, "model": model if source == "ollama" else None,
        "claims": claims, "evidence": evidence, "note": note,
    })


def configured_model() -> str | None:
    return os.environ.get("INCIDENT_OLLAMA_MODEL") or None
