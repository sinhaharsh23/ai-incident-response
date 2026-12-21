import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from incident_response.api import app, get_store
from incident_response.demo_service import app as demo_app
from incident_response.detection import Finding, Severity
from incident_response.remediation import RemediationStore, execute_reset
from incident_response.storage import IncidentStore


class RemediationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.incidents = IncidentStore(Path(directory.name) / "test.sqlite3")
        self.store = RemediationStore(self.incidents)
        self.incident = self.incidents.record(
            Finding("demo-service", Severity.CRITICAL, "Health check failed")
        )

    def test_requires_approval_and_records_events(self):
        item = self.store.propose(self.incident.id)
        self.assertEqual(self.store.propose(self.incident.id).id, item.id)
        with self.assertRaises(ValueError):
            self.store.transition(item.id, "approved", "running", "test")
        self.store.transition(item.id, "pending", "approved", "test")
        self.assertEqual([event["status"] for event in self.store.events(item.id)],
                         ["pending", "approved"])

    def test_other_services_and_resolved_incidents_are_rejected(self):
        other = self.incidents.record(Finding("payments", Severity.CRITICAL, "Health check failed"))
        with self.assertRaises(ValueError):
            self.store.propose(other.id)
        self.incidents.resolve(self.incident.id)
        with self.assertRaises(ValueError):
            self.store.propose(self.incident.id)

    @patch.dict(os.environ, {"DEMO_REMEDIATION_TOKEN": "test"})
    @patch("incident_response.remediation.probe")
    @patch("incident_response.remediation.urlopen")
    def test_execution_verifies_and_cannot_repeat(self, open_url, probe):
        probe.return_value.healthy = True
        item = self.store.propose(self.incident.id)
        self.store.transition(item.id, "pending", "approved", "test")
        result = execute_reset(self.store, item.id)
        self.assertEqual(result.status, "succeeded")
        self.assertEqual([event["status"] for event in self.store.events(item.id)],
                         ["pending", "approved", "running", "succeeded"])
        with self.assertRaises(ValueError):
            execute_reset(self.store, item.id)
        self.assertEqual(open_url.call_count, 1)

    @patch.dict(os.environ, {"DEMO_REMEDIATION_TOKEN": "test"})
    @patch("incident_response.remediation.probe")
    @patch("incident_response.remediation.urlopen")
    def test_failed_verification_and_attempt_limit(self, open_url, probe):
        probe.return_value.healthy = False
        for _ in range(2):
            item = self.store.propose(self.incident.id)
            self.store.transition(item.id, "pending", "approved", "test")
            self.assertEqual(execute_reset(self.store, item.id).status, "failed")
        with self.assertRaises(ValueError):
            self.store.propose(self.incident.id)

    def test_resolved_before_execution_is_rejected(self):
        item = self.store.propose(self.incident.id)
        self.store.transition(item.id, "pending", "approved", "test")
        self.incidents.resolve(self.incident.id)
        with self.assertRaises(ValueError):
            self.store.transition(item.id, "approved", "running", "test")

    def test_api_approval_flow(self):
        app.dependency_overrides[get_store] = lambda: self.incidents
        self.addCleanup(app.dependency_overrides.clear)
        with TestClient(app) as client:
            item = client.post(f"/incidents/{self.incident.id}/remediations").json()
            response = client.post(f"/remediations/{item['id']}/approve")
            self.assertEqual(response.json()["status"], "approved")
            self.assertEqual(client.post(f"/remediations/{item['id']}/approve").status_code, 409)
            self.assertEqual(len(client.get(f"/remediations/{item['id']}/events").json()), 2)

    @patch.dict(os.environ, {"DEMO_REMEDIATION_TOKEN": "test"})
    def test_demo_reset_requires_token(self):
        with TestClient(demo_app) as client:
            client.post("/demo/state", json={"healthy": False})
            self.addCleanup(lambda: client.post("/demo/state", json={}))
            self.assertEqual(client.post("/demo/reset").status_code, 403)
            self.assertEqual(client.post("/demo/reset", headers={"X-Demo-Token": "test"}).status_code, 200)
            self.assertEqual(client.get("/health").status_code, 200)
