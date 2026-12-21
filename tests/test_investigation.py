import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from incident_response.api import app, get_store
from incident_response.detection import Finding, Severity
from incident_response.investigation import InvestigationStore, investigate
from incident_response.storage import IncidentStore


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.incidents = IncidentStore(Path(directory.name) / "test.sqlite3")
        self.store = InvestigationStore(self.incidents)
        self.incident = self.incidents.record(
            Finding("demo-service", Severity.CRITICAL, "Health check failed"), latency_ms=15
        )

    def test_evidence_and_saved_summary(self):
        self.store.add_log(self.incident.id, "Dependency connection timed out")
        result = investigate(self.store, self.incident.id)
        self.assertEqual(result["source"], "rules")
        self.assertEqual([item["source"] for item in result["evidence"]],
                         ["incident", "observation", "log"])
        self.assertEqual(self.store.latest(self.incident.id), result)

    def test_missing_incident_and_blank_log(self):
        with self.assertRaises(LookupError):
            self.store.add_log("missing", "test")
        with self.assertRaises(ValueError):
            self.store.add_log(self.incident.id, "  ")
        with self.assertRaises(LookupError):
            investigate(self.store, "missing")

    @patch("incident_response.evaluation.classify_model")
    def test_model_selected_evidence_is_rendered(self, classify):
        from incident_response.evaluation import Classification, Diagnosis

        classify.return_value = Classification(category=Diagnosis.UNKNOWN, evidence_ids=["E2"])
        result = investigate(self.store, self.incident.id, model="local-test")
        self.assertEqual(result["source"], "ollama")
        self.assertEqual(result["model"], "local-test")
        self.assertEqual(result["claims"][1]["evidence_ids"], ["E2"])
        self.assertIn("15.00 ms", result["claims"][1]["text"])

    @patch("incident_response.evaluation.classify_model", side_effect=OSError("offline"))
    def test_model_failure_falls_back(self, _):
        result = investigate(self.store, self.incident.id, model="local-test")
        self.assertEqual(result["source"], "rules")
        self.assertIn("invalid", result["note"])

    def test_api_flow(self):
        app.dependency_overrides[get_store] = lambda: self.incidents
        self.addCleanup(app.dependency_overrides.clear)
        with TestClient(app) as client:
            path = f"/incidents/{self.incident.id}"
            self.assertEqual(client.post(path + "/evidence", json={"message": "Timeout"}).status_code, 200)
            result = client.post(path + "/investigations")
            self.assertEqual(result.status_code, 200)
            self.assertEqual(client.get(path + "/investigations/latest").json(), result.json())
            self.assertEqual(client.post("/incidents/missing/investigations").status_code, 404)

    def test_observation_description_does_not_infer_trends(self):
        from incident_response.investigation import describe_evidence

        claim = describe_evidence({"id": "E2", "source": "observation",
                                   "data": {"recorded_at": "2026-01-01T00:00:00+00:00",
                                            "latency_ms": 0.55}})
        self.assertIn("0.55 ms", claim["text"])
        self.assertNotIn("increased", claim["text"])
        self.assertEqual(claim["evidence_ids"], ["E2"])

    @patch("incident_response.evaluation.classify_model")
    def test_explicit_demo_log_fills_unknown_model_result(self, classify):
        from incident_response.evaluation import Classification, Diagnosis

        classify.return_value = Classification(category=Diagnosis.UNKNOWN, evidence_ids=["E2"])
        self.store.add_log(self.incident.id, "Dependency timed out in simulated upstream request")
        result = investigate(self.store, self.incident.id, model="local-test")
        self.assertEqual(result["diagnosis"]["category"], "dependency_failure")
        self.assertEqual(result["diagnosis"]["source"], "demo_log_rule")
        self.assertEqual(result["diagnosis"]["model_category"], "unknown")
        self.assertIn("Dependency timed out", result["claims"][-1]["text"])

    def test_conflicting_demo_signals_do_not_override_unknown(self):
        from incident_response.evaluation import demo_log_fallback

        evidence = [
            {"id": "E1", "source": "incident", "data": {"service": "demo-service"}},
            {"id": "E2", "source": "log", "data": {
                "message": "Dependency timed out in simulated upstream request"}},
            {"id": "E3", "source": "log", "data": {
                "message": "Worker reported out of memory in simulated workload"}},
        ]
        self.assertIsNone(demo_log_fallback(evidence))
