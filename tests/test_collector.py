import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from incident_response.collector import probe, submit
from incident_response.detection import Observation


class CollectorTests(unittest.TestCase):
    @patch("incident_response.collector.urlopen")
    def test_successful_probe(self, open_url):
        open_url.return_value.__enter__.return_value.status = 200
        observation = probe("demo", "http://localhost/health", 3)
        self.assertTrue(observation.healthy)
        self.assertGreaterEqual(observation.latency_ms, 0)

    @patch("incident_response.collector.urlopen")
    def test_failed_probe(self, open_url):
        for error in (URLError("offline"), HTTPError("http://localhost", 503, "", {}, None)):
            with self.subTest(error=error):
                open_url.side_effect = error
                self.assertFalse(probe("demo", "http://localhost", 3).healthy)

    @patch("incident_response.collector.urlopen")
    def test_submit_sends_observation(self, open_url):
        open_url.return_value.__enter__.return_value.read.return_value = b'{"incident":null}'
        submit(Observation("demo", False, 12), "http://localhost:8000/", 3)
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "http://localhost:8000/observations")
        self.assertEqual(request.method, "POST")
        self.assertEqual(json.loads(request.data)["healthy"], False)
