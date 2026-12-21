import os
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from incident_response.auth import LoginLimiter
from incident_response.demo_service import app as demo
from incident_response.operator_routes import install_operator_routes, page_policy
from incident_response.dashboard import DASHBOARD_PAGE
from incident_response.api import app
from incident_response.log_collection import fetch_logs

TOKEN = "x" * 64


class SecurityTests(unittest.TestCase):
    def test_limiter_bounds_attempts_and_capacity(self):
        limiter = LoginLimiter(limit=2, capacity=2)
        limiter.failure("a")
        limiter.failure("a")
        self.assertFalse(limiter.allowed("a"))
        limiter.clear("a")
        self.assertTrue(limiter.allowed("a"))
        for client in ("b", "c", "d"):
            limiter.failure(client)
        self.assertLessEqual(len(limiter.attempts), 2)

    @patch.dict(os.environ, {"INCIDENT_OPERATOR_TOKEN": TOKEN})
    def test_login_throttled_and_page_policy(self):
        local = FastAPI()
        install_operator_routes(local)
        with TestClient(local) as client:
            for _ in range(5):
                self.assertEqual(client.post("/session", data={"token": "bad"},
                                              headers={"Origin": "http://testserver"}).status_code, 401)
            self.assertEqual(client.post("/session", data={"token": TOKEN},
                                          headers={"Origin": "http://testserver"}).status_code, 429)
            response = client.get("/login")
            self.assertIn("Content-Security-Policy", response.headers)
        self.assertNotIn("unsafe-inline", page_policy(DASHBOARD_PAGE))

    @patch.dict(os.environ, {"INCIDENT_REQUIRE_AUTH": "1", "INCIDENT_OPERATOR_TOKEN": ""})
    def test_required_auth_fails_closed(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/incidents").status_code, 503)

    @patch.dict(os.environ, {"DEMO_REQUIRE_AUTH": "1", "DEMO_REMEDIATION_TOKEN": TOKEN})
    def test_demo_controls_require_token(self):
        with TestClient(demo) as client:
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/demo/logs").status_code, 403)
            self.assertEqual(client.post("/demo/scenario", json={"scenario": "healthy"}).status_code, 403)
            self.assertEqual(client.get("/demo/logs", headers={"X-Demo-Token": TOKEN}).status_code, 200)

    def test_authenticated_log_fetch_rejects_other_destinations(self):
        with self.assertRaises(ValueError):
            fetch_logs("http://example.com/demo/logs", 3, TOKEN)
