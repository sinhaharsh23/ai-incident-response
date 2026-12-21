import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from incident_response.detection import Finding, Severity
from incident_response.storage import IncidentStore


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "incidents.sqlite3"
        self.store = IncidentStore(self.path)
        self.finding = Finding("payments", Severity.CRITICAL, "Health check failed")

    def test_record_persists_and_deduplicates(self):
        first = self.store.record(self.finding)
        second = self.store.record(self.finding)
        self.assertEqual(first.id, second.id)
        self.assertEqual(second.occurrences, 2)
        self.assertEqual(IncidentStore(self.path).get(first.id), second)

    def test_resolved_incident_can_recur(self):
        first = self.store.record(self.finding)
        resolved = self.store.resolve(first.id)
        self.assertEqual(resolved.status, "resolved")
        self.assertIsNotNone(resolved.resolved_at)
        self.assertEqual(self.store.resolve(first.id), resolved)
        next_incident = self.store.record(self.finding)
        self.assertNotEqual(first.id, next_incident.id)
        self.assertEqual(len(self.store.list()), 2)

    def test_missing_incident(self):
        self.assertIsNone(self.store.get("missing"))
        self.assertIsNone(self.store.resolve("missing"))

    def test_concurrent_reports_deduplicate(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            incidents = list(executor.map(lambda _: self.store.record(self.finding), range(12)))
        self.assertEqual(len({incident.id for incident in incidents}), 1)
        self.assertEqual(self.store.list()[0].occurrences, 12)
