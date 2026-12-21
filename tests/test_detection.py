import unittest

from incident_response.detection import Observation, Severity, detect


class DetectionTests(unittest.TestCase):
    def test_healthy_service_has_no_finding(self):
        self.assertIsNone(detect(Observation("payments", True, 120)))

    def test_failed_health_check_takes_priority(self):
        finding = detect(Observation("payments", False, 2000))
        self.assertIsNotNone(finding)
        self.assertEqual(finding.severity, Severity.CRITICAL)

    def test_slow_service_is_a_warning(self):
        finding = detect(Observation("payments", True, 1001))
        self.assertIsNotNone(finding)
        self.assertEqual(finding.severity, Severity.WARNING)

    def test_threshold_is_inclusive(self):
        self.assertIsNone(detect(Observation("payments", True, 1000)))

    def test_invalid_latency_is_rejected(self):
        for latency in (-1, float("nan"), float("inf")):
            with self.subTest(latency=latency), self.assertRaises(ValueError):
                Observation("payments", True, latency)

    def test_blank_service_and_invalid_threshold_are_rejected(self):
        with self.assertRaises(ValueError):
            Observation("  ", True, 10)
        with self.assertRaises(ValueError):
            detect(Observation("payments", True, 10), latency_limit_ms=0)
