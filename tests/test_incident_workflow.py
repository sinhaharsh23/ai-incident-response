"""Integration tests across API, SQLite, demo service and recovery policy."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from incident_response.api import app, get_store
from incident_response import demo_service
from incident_response.demo_service import app as demo_app
from incident_response.detection import Observation
from incident_response.storage import IncidentStore

TOKEN = "integration-test-token"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        with demo_service.log_lock:
            demo_service.recent_logs.clear()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = IncidentStore(Path(directory.name) / "test.sqlite3")
        app.dependency_overrides[get_store] = lambda: store
        self.addCleanup(app.dependency_overrides.clear)
        self.api = TestClient(app)
        self.demo = TestClient(demo_app)
        self.addCleanup(self.api.close)
        self.addCleanup(self.demo.close)
        self.addCleanup(lambda: self.demo.post("/demo/scenario", json={"scenario": "healthy"}))

    def simulate_collection(self, scenario):
        response = self.demo.post("/demo/scenario", json={"scenario": scenario})
        self.assertEqual(response.status_code, 200)
        started = time.monotonic()
        health = self.demo.get("/health")
        latency_ms = (time.monotonic() - started) * 1000
        observation = {
            "service": "demo-service", "healthy": health.is_success,
            "latency_ms": latency_ms,
        }
        result = self.api.post("/observations", json=observation).json()
        incident = result["incident"]
        events = self.demo.get("/demo/logs").json()
        self.assertEqual(self.api.post(
            f"/incidents/{incident['id']}/collected-logs", json=events
        ).status_code, 200)
        return incident

    def test_dependency_failure_investigation_and_recovery(self):
        incident = self.simulate_collection("dependency_failure")
        self.assertEqual(incident["severity"], "critical")
        path = f"/incidents/{incident['id']}"
        investigation = self.api.post(path + "/investigations").json()
        self.assertEqual(investigation["diagnosis"]["category"], "dependency_failure")
        proposal = self.api.post(path + "/remediations").json()
        action = f"/remediations/{proposal['id']}"
        self.assertEqual(self.api.post(action + "/execute").status_code, 409)
        self.assertEqual(self.api.post(action + "/approve").json()["status"], "approved")

        def health_probe(service, url, timeout):
            return Observation(service, self.demo.get("/health").is_success, 1)

        # The transport is replaced with an in-process call to the demo app.
        from contextlib import nullcontext
        with patch.dict(os.environ, {"DEMO_REMEDIATION_TOKEN": TOKEN}), \
             patch("incident_response.remediation.urlopen", side_effect=lambda req, timeout:
                   self.reset_context(req, nullcontext)), \
             patch("incident_response.remediation.probe", side_effect=health_probe):
            result = self.api.post(action + "/execute").json()
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(self.demo.get("/health").status_code, 200)
        events = self.api.get(action + "/events").json()
        self.assertEqual([event["status"] for event in events],
                         ["pending", "approved", "running", "succeeded"])
        self.assertEqual(self.api.post(path + "/resolve").json()["status"], "resolved")
        self.assertEqual(self.api.post(action + "/execute").status_code, 409)

    def reset_context(self, request, nullcontext):
        response = self.demo.post("/demo/reset", headers={
            "X-Demo-Token": request.get_header("X-demo-token")
        })
        response.raise_for_status()
        return nullcontext(response)

    def test_resource_failure_and_slow_response(self):
        resource = self.simulate_collection("resource_pressure")
        result = self.api.post(f"/incidents/{resource['id']}/investigations").json()
        self.assertEqual(result["diagnosis"]["category"], "resource_pressure")
        slow = self.simulate_collection("slow_response")
        self.assertEqual(slow["severity"], "warning")
        self.assertEqual(self.api.post(f"/incidents/{slow['id']}/remediations").status_code, 409)

    def test_failed_reset_is_audited(self):
        incident = self.simulate_collection("dependency_failure")
        proposal = self.api.post(f"/incidents/{incident['id']}/remediations").json()
        action = f"/remediations/{proposal['id']}"
        self.api.post(action + "/approve")
        with patch.dict(os.environ, {"DEMO_REMEDIATION_TOKEN": TOKEN}), \
             patch("incident_response.remediation.urlopen", side_effect=OSError("offline")):
            result = self.api.post(action + "/execute").json()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.demo.get("/health").status_code, 503)
        self.assertEqual(self.api.get(action + "/events").json()[-1]["status"], "failed")

    def test_invalid_scenario_is_rejected(self):
        self.assertEqual(self.demo.post("/demo/scenario", json={"scenario": "invalid"}).status_code, 422)
