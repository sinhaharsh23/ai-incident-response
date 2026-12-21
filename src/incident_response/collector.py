"""Poll a configured service and submit observations to the incident API."""

import argparse
import json
import logging
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from incident_response.detection import Observation
from incident_response.log_collection import fetch_logs, send_logs

logger = logging.getLogger(__name__)


def probe(service: str, health_url: str, timeout: float) -> Observation:
    started = time.monotonic()
    healthy = False
    try:
        with urlopen(health_url, timeout=timeout) as response:
            healthy = 200 <= response.status < 300
    except (HTTPError, URLError, TimeoutError, OSError):
        logger.warning("Health check failed for %s", service)
    elapsed_ms = (time.monotonic() - started) * 1000
    return Observation(service, healthy, elapsed_ms)


def submit(observation: Observation, api_url: str, timeout: float) -> dict:
    payload = json.dumps({
        "service": observation.service,
        "healthy": observation.healthy,
        "latency_ms": observation.latency_ms,
    }).encode()
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("INCIDENT_OPERATOR_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(
        api_url.rstrip("/") + "/observations",
        data=payload,
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", default="demo-service")
    parser.add_argument("--health-url", default="http://127.0.0.1:8001/health")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--log-url", help="Optional demo log endpoint to collect during incidents")
    parser.add_argument("--authenticated-demo-logs", action="store_true")
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--timeout", type=float, default=3)
    args = parser.parse_args()
    if not 0 < args.interval < float("inf") or not 0 < args.timeout < float("inf"):
        parser.error("interval and timeout must be finite and positive")
    if not args.service.strip() or len(args.service) > 120:
        parser.error("service must contain 1–120 characters")
    demo_token = os.environ.get("DEMO_REMEDIATION_TOKEN") if args.authenticated_demo_logs else None
    if args.authenticated_demo_logs and (not demo_token or not args.log_url):
        parser.error("authenticated demo logs require a token and --log-url")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        while True:
            observation = probe(args.service, args.health_url, args.timeout)
            try:
                result = submit(observation, args.api_url, args.timeout)
                incident = result.get("incident")
                if args.log_url and incident:
                    try:
                        events = fetch_logs(args.log_url, args.timeout, demo_token)
                        send_logs(incident["id"], events, args.api_url, args.timeout,
                                  os.environ.get("INCIDENT_OPERATOR_TOKEN"))
                    except (OSError, ValueError, KeyError):
                        logger.exception("Could not collect logs for %s", incident["id"])
                logger.info("Reported %s healthy=%s latency=%.0fms",
                            observation.service, observation.healthy, observation.latency_ms)
            except (HTTPError, URLError, TimeoutError, OSError, ValueError):
                logger.exception("Could not submit observation")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        logger.info("Collector stopped")


if __name__ == "__main__":
    main()
