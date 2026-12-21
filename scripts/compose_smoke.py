"""Exercise a disposable Compose deployment on localhost."""

import json
import os
import time
from urllib.request import Request, urlopen

API = "http://127.0.0.1:" + os.environ.get("INCIDENT_API_PORT", "8000")
DEMO = "http://127.0.0.1:8001"


def request(url, payload=None, token=None, demo_token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if demo_token:
        headers["X-Demo-Token"] = demo_token
    data = json.dumps(payload).encode() if payload is not None else None
    with urlopen(Request(url, data=data, headers=headers), timeout=10) as response:
        return json.load(response)


def main():
    token = os.environ["INCIDENT_OPERATOR_TOKEN"]
    request(DEMO + "/demo/scenario", {"scenario": "dependency_failure"},
            demo_token=os.environ["DEMO_REMEDIATION_TOKEN"])
    deadline = time.monotonic() + 45
    incident = None
    while time.monotonic() < deadline:
        incidents = request(API + "/incidents", token=token)
        incident = next((i for i in incidents if i["service"] == "demo-service"
                         and i["status"] == "open"), None)
        if incident:
            break
        time.sleep(1)
    if not incident:
        raise RuntimeError("Collector did not create an incident")

    proposal = request(API + f"/incidents/{incident['id']}/remediations", {}, token)
    action = API + f"/remediations/{proposal['id']}"
    request(action + "/approve", {}, token)
    result = request(action + "/execute", {}, token)
    if result["status"] != "succeeded":
        raise RuntimeError("Recovery failed")
    events = request(action + "/events", token=token)
    if [event["status"] for event in events] != ["pending", "approved", "running", "succeeded"]:
        raise RuntimeError("Unexpected audit history")
    print("Compose detection and approved recovery passed")


if __name__ == "__main__":
    main()
