import os
import unittest
from unittest.mock import patch

from incident_response.remediation import demo_url


class DeploymentConfigTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_default_target_is_local(self):
        self.assertEqual(demo_url(), "http://127.0.0.1:8001")

    @patch.dict(os.environ, {"INCIDENT_COMPOSE_DEMO": "1"})
    def test_compose_target_is_fixed(self):
        self.assertEqual(demo_url(), "http://demo-service:8001")

    @patch.dict(os.environ, {"INCIDENT_COMPOSE_DEMO": "http://example.com"})
    def test_arbitrary_target_is_not_accepted(self):
        self.assertEqual(demo_url(), "http://127.0.0.1:8001")
