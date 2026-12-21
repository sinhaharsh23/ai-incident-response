import json
import unittest
from pathlib import Path
from unittest.mock import patch

from incident_response.evaluation import classify_model, evaluate


class EvaluationTests(unittest.TestCase):
    def test_labelled_baseline(self):
        cases = json.loads(Path("eval/incidents.json").read_text())
        result = evaluate(cases)
        self.assertEqual(result["total"], 7)
        self.assertEqual(result["correct"], 7)
        self.assertEqual(result["errors"], 0)

    @patch("incident_response.evaluation.urlopen")
    def test_model_rejects_invalid_citations(self, open_url):
        response = {"response": json.dumps({"category": "unknown", "evidence_ids": ["E99"]})}
        open_url.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
        with self.assertRaises(ValueError):
            classify_model([{"id": "E1", "data": {}}], "test")

    @patch("incident_response.evaluation.urlopen", side_effect=OSError("offline"))
    def test_model_errors_count_against_accuracy(self, _):
        result = evaluate([{"id": "case", "expected": "unknown",
                            "evidence": [{"id": "E1", "data": {}}]}], "test")
        self.assertEqual(result["accuracy"], 0)
        self.assertEqual(result["errors"], 1)

    @patch("incident_response.evaluation.classify_model")
    def test_unknown_predictions_are_visible(self, classify):
        from incident_response.evaluation import Classification, Diagnosis

        classify.return_value = Classification(category=Diagnosis.UNKNOWN, evidence_ids=["E1"])
        cases = json.loads(Path("eval/incidents.json").read_text())
        result = evaluate(cases, "test")
        self.assertEqual(result["known_cases"], 5)
        self.assertEqual(result["known_correct"], 0)
        self.assertEqual(result["known_accuracy"], 0)
        self.assertEqual(result["unknown_predictions"], 7)

    @patch("incident_response.evaluation.urlopen")
    def test_prompt_explains_categories(self, open_url):
        response = {"response": json.dumps({"category": "latency", "evidence_ids": ["E1"]})}
        open_url.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
        classify_model([{"id": "E1", "data": {"reason": "Latency threshold exceeded"}}], "test")
        payload = json.loads(open_url.call_args.args[0].data)
        self.assertIn("resource_pressure means", payload["system"])
        self.assertIn("need not prove a root cause", payload["system"])
        self.assertIn("HTTP 503 alone provides no evidence", payload["system"])

    def test_latency_requires_cited_timing_signal(self):
        from incident_response.evaluation import Classification, Diagnosis, check_latency_evidence

        prediction = Classification(category=Diagnosis.LATENCY, evidence_ids=["E1"])
        generic = [{"id": "E1", "data": {"reason": "Health check failed", "latency_ms": 1.2}}]
        self.assertEqual(check_latency_evidence(prediction, generic).category, Diagnosis.UNKNOWN)
        slow = [{"id": "E1", "data": {"reason": "Latency threshold exceeded"}}]
        self.assertEqual(check_latency_evidence(prediction, slow).category, Diagnosis.LATENCY)
        uncited = generic + [{"id": "E2", "data": {"message": "Slow response"}}]
        self.assertEqual(check_latency_evidence(prediction, uncited).category, Diagnosis.UNKNOWN)

    def test_all_specific_categories_require_cited_signals(self):
        from incident_response.evaluation import Classification, Diagnosis, check_category_evidence

        evidence = [{"id": "E1", "data": {"message": "Request failed"}},
                    {"id": "E2", "data": {"message": "CPU saturation detected"}}]
        for category in (Diagnosis.DEPENDENCY, Diagnosis.RESOURCE, Diagnosis.LATENCY):
            with self.subTest(category=category):
                result = Classification(category=category, evidence_ids=["E1"])
                self.assertEqual(check_category_evidence(result, evidence).category, Diagnosis.UNKNOWN)
        resource = Classification(category=Diagnosis.RESOURCE, evidence_ids=["E2"])
        self.assertEqual(check_category_evidence(resource, evidence).category, Diagnosis.RESOURCE)

    def test_negated_signal_is_not_accepted(self):
        from incident_response.evaluation import Classification, Diagnosis, check_category_evidence

        result = Classification(category=Diagnosis.DEPENDENCY, evidence_ids=["E1"])
        evidence = [{"id": "E1", "data": {"message": "No evidence of connection refused"}}]
        self.assertEqual(check_category_evidence(result, evidence).category, Diagnosis.UNKNOWN)
