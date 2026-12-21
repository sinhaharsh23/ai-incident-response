import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from incident_response.api import app, get_store
from incident_response.demo_service import app as demo_app
from incident_response.detection import Finding, Severity
from incident_response.investigation import InvestigationStore
from incident_response.log_collection import fetch_logs, send_logs
from incident_response.storage import IncidentStore


class LogCollectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.incidents = IncidentStore(Path(directory.name) / "test.sqlite3")
        self.incident = self.incidents.record(Finding("demo-service", Severity.CRITICAL, "Health check failed"))
        self.store = InvestigationStore(self.incidents)
        self.event = {"event_id": "event-1", "message": "Dependency timed out",
                      "recorded_at": datetime.now(UTC).isoformat()}

    def test_deduplicates_and_excludes_old_logs(self):
        old = {**self.event, "event_id": "old",
               "recorded_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat()}
        self.assertEqual(self.store.collect_logs(self.incident.id, [self.event, old]), 1)
        self.assertEqual(self.store.collect_logs(self.incident.id, [self.event]), 0)
        self.assertEqual(self.store.evidence(self.incident.id)[-1]["data"]["message"],
                         self.event["message"])

    def test_ingestion_api_validates_events(self):
        app.dependency_overrides[get_store] = lambda: self.incidents
        self.addCleanup(app.dependency_overrides.clear)
        with TestClient(app) as client:
            path = f"/incidents/{self.incident.id}/collected-logs"
            self.assertEqual(client.post(path, json=[self.event]).json()["inserted"], 1)
            self.assertEqual(client.post(path, json=[{**self.event, "recorded_at": "invalid"}]).status_code, 422)
            self.assertEqual(client.post("/incidents/missing/collected-logs", json=[self.event]).status_code, 404)

    @patch("incident_response.log_collection.urlopen")
    def test_fetch_and_send(self, open_url):
        open_url.return_value.__enter__.return_value.read.return_value = json.dumps([self.event]).encode()
        events = fetch_logs("http://localhost/demo/logs", 3)
        send_logs(self.incident.id, events, "http://localhost:8000", 3, "token")
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer token")
        self.assertEqual(json.loads(request.data)[0]["event_id"], "event-1")

    def test_demo_generates_log(self):
        with TestClient(demo_app) as client:
            client.post("/demo/state", json={"healthy": False})
            logs = client.get("/demo/logs").json()
            self.assertIn("healthy=False", logs[-1]["message"])
            client.post("/demo/state", json={"healthy": True})
