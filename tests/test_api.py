import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from incident_response.api import app, get_store
from incident_response.storage import IncidentStore


class ApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = IncidentStore(Path(directory.name) / "test.sqlite3")
        app.dependency_overrides[get_store] = lambda: store
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_health(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_incident_lifecycle(self):
        observation = {"service": "payments", "healthy": False, "latency_ms": 20}
        first = self.client.post("/observations", json=observation).json()
        second = self.client.post("/observations", json=observation).json()
        incident_id = first["incident"]["id"]
        self.assertEqual(second["incident"]["id"], incident_id)
        self.assertEqual(second["incident"]["occurrences"], 2)
        self.assertEqual(first["finding"]["severity"], "critical")
        self.assertEqual(len(self.client.get("/incidents").json()), 1)
        self.assertEqual(self.client.get(f"/incidents/{incident_id}").status_code, 200)
        result = self.client.post(f"/incidents/{incident_id}/resolve")
        self.assertEqual(result.json()["status"], "resolved")

    def test_invalid_and_missing_requests(self):
        response = self.client.post("/observations", json={
            "service": "payments", "healthy": True, "latency_ms": -1
        })
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/incidents/missing").status_code, 404)
        self.assertEqual(self.client.post("/incidents/missing/resolve").status_code, 404)
