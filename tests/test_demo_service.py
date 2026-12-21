import unittest

from fastapi.testclient import TestClient

from incident_response.demo_service import app


class DemoServiceTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(lambda: self.client.post("/demo/state", json={}))
        self.client.post("/demo/state", json={})

    def test_health_can_be_simulated(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.client.post("/demo/state", json={"healthy": False})
        self.assertEqual(self.client.get("/health").status_code, 503)
        self.client.post("/demo/state", json={"healthy": True})
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_invalid_delay_is_rejected(self):
        self.assertEqual(self.client.post("/demo/state", json={"delay_ms": -1}).status_code, 422)
