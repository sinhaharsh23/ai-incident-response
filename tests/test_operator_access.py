import os
import time
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from incident_response.api import app, get_store
from incident_response.storage import IncidentStore
from incident_response.auth import COOKIE, create_session, valid_session
from incident_response.collector import submit
from incident_response.detection import Observation

TOKEN = "a" * 64
ORIGIN = "http://testserver"


@patch.dict(os.environ, {"INCIDENT_OPERATOR_TOKEN": TOKEN})
class OperatorAccessTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = IncidentStore(Path(directory.name) / "test.sqlite3")
        app.dependency_overrides[get_store] = lambda: store
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_api_requires_authentication(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/incidents").status_code, 401)
        self.assertEqual(self.client.get("/incidents", headers={
            "Authorization": "Bearer " + TOKEN
        }).status_code, 200)

    def test_login_and_csrf_protection(self):
        self.assertEqual(self.client.get("/dashboard", follow_redirects=False).status_code, 303)
        self.assertEqual(self.client.post("/session", data={"token": TOKEN}).status_code, 403)
        self.assertEqual(self.client.post("/session", data={"token": "wrong"},
                                          headers={"Origin": ORIGIN}).status_code, 401)
        response = self.client.post("/session", data={"token": TOKEN},
                                    headers={"Origin": ORIGIN}, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        self.assertEqual(self.client.post("/observations", json={
            "service": "demo", "healthy": True, "latency_ms": 10
        }).status_code, 403)
        self.assertEqual(self.client.post("/session/logout", headers={
            "Origin": "http://other.example"
        }).status_code, 403)
        self.assertEqual(self.client.post("/session/logout", headers={"Origin": ORIGIN}).status_code, 200)
        self.assertEqual(self.client.get("/incidents").status_code, 401)

    def test_session_is_signed_and_expires(self):
        session = create_session(TOKEN)
        self.assertTrue(valid_session(session, TOKEN))
        self.assertFalse(valid_session(session, "b" * 64))
        self.assertFalse(valid_session(session + "x", TOKEN))
        with patch("incident_response.auth.time.time", return_value=time.time() + 40000):
            self.assertFalse(valid_session(session, TOKEN))

    @patch("incident_response.collector.urlopen")
    def test_collector_sends_bearer_token(self, open_url):
        open_url.return_value.__enter__.return_value.read.return_value = b'{"incident":null}'
        submit(Observation("demo", True, 10), ORIGIN, 3)
        request = open_url.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer " + TOKEN)

    def test_short_token_fails_closed(self):
        with patch.dict(os.environ, {"INCIDENT_OPERATOR_TOKEN": "short"}):
            self.assertEqual(self.client.get("/incidents").status_code, 503)
