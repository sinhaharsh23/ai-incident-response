# AI Incident Response and Automated Remediation Platform

A local-first incident response demo for learning and portfolio use. It
monitors a disposable service, records incidents, collects logs, suggests a
diagnosis and lets an operator approve a restricted recovery action. The API
checks service health after recovery and records the outcome.

Use it to practise incident triage, evidence review, controlled remediation
and audit logging. It is **not ready to operate on production systems**.
The only supported recovery action resets the included demo service.

## Contents

- [How it works](#how-it-works)
- [Install and run with Docker](#install-and-run-with-docker)
- [Walk through an incident](#walk-through-an-incident)
- [Use the API](#use-the-api)
- [Monitor another local service](#monitor-another-local-service)
- [Run without Docker](#run-without-docker)
- [Optional local AI](#optional-local-ai)
- [Tests and evaluation](#tests-and-evaluation)
- [Troubleshooting](#troubleshooting)
- [Security and data](#security-and-data)
- [Project files](#project-files)

## How it works

1. The collector checks the demo service every five seconds.
2. The API groups repeated matching failures into an open incident in SQLite.
3. During a finding, the collector also sends recent demo logs.
4. **Investigate** saves an evidence snapshot and a suggested category. Rules
   work without a model. Optional local Ollama inference can assist.
5. An operator proposes, approves and executes a demo reset. The API checks
   health and saves each transition in the audit trail.
6. Resolve the incident manually after checking recovery. Healthy observations
   do not automatically close an incident.

An `unknown` diagnosis means the available evidence did not support a specific
category. A category is a suggestion, not proof of root cause.

## Install and run with Docker

### 1. Prepare your computer

- Download or clone the repository from its owner, then open the folder
  containing `compose.yaml`, `Dockerfile` and `README.md` in VS Code.
  The commands below run from that folder. Use `pwd` and `ls` to check
  your location.
- Install and start [Docker Desktop](https://docs.docker.com/desktop/setup/install/).
  On Linux, Docker Engine with the Compose plugin also works. On Windows,
  these shell examples can be run in WSL with Docker access enabled.
- Use a macOS/Linux/WSL shell with `openssl` available. The first build needs
  internet access to download the Python image and packages.

Open a terminal in the project folder. Check that Docker is ready

```bash
docker --version
docker compose version
docker info
```

If `docker` is missing on macOS, open Docker Desktop and reopen the terminal.
If its CLI is installed under `~/.docker/bin`, run

```bash
export PATH="$HOME/.docker/bin:$PATH"
```

### 2. Create private tokens

The operator token protects the API and console. A separate token protects
demo controls and recovery. Generate the files once. These commands leave
existing files unchanged

```bash
if [ ! -e .env.operator ]; then
  (umask 077; printf 'export INCIDENT_OPERATOR_TOKEN=%s\n' "$(openssl rand -hex 32)" > .env.operator)
fi
if [ ! -e .env.demo ]; then
  (umask 077; printf 'export DEMO_REMEDIATION_TOKEN=%s\n' "$(openssl rand -hex 32)" > .env.demo)
fi
```

Keep both files private. They are excluded from Git and Docker builds.
Use different random tokens for each installation.

### 3. Start the services

This guide uses port 8002 for the API to avoid conflicts with an existing
local API. The demo uses port 8001. Stop any other service using those ports
if you intend to replace it.

```bash
export INCIDENT_API_PORT=8002
source .env.operator
source .env.demo
docker compose up --build -d
```

Check the result

```bash
docker compose ps
docker compose logs --tail=20 collector
```

The API and demo should show `healthy`. The collector should be running and
log `Reported demo-service healthy=True`.

Open [the dashboard](http://127.0.0.1:8002/dashboard). Sign in with the value
after `INCIDENT_OPERATOR_TOKEN=` in your private `.env.operator` file.
You can view the file locally with `cat .env.operator`. Never post the token
in chat, screenshots or issue reports.

If you prefer port 8000, run `unset INCIDENT_API_PORT` before starting
Compose and use 8000 in every URL below. Keep the chosen port exported when running Compose commands.

### 4. Stop or restart

```bash
docker compose down
```

This stops the containers and keeps the named SQLite volume. To start again,
source the token files, set the port and run `docker compose up -d`.

## Walk through an incident

These steps assume Docker is running on port 8002 as above. Use the dashboard
in your browser and a second terminal for commands. In that terminal load
the same variables

```bash
export INCIDENT_API_PORT=8002
export API_URL="http://127.0.0.1:${INCIDENT_API_PORT}"
source .env.operator
source .env.demo
```

### 1. Simulate a dependency failure

```bash
curl -f -X POST http://127.0.0.1:8001/demo/scenario \
  -H "X-Demo-Token: $DEMO_REMEDIATION_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"scenario":"dependency_failure"}'
```

The demo returns an unhealthy state. Wait at least one collector interval
(five seconds), then click **Refresh** on the dashboard. Select the open
`demo-service` incident.

Other scenarios are `resource_pressure`, `slow_response` and `healthy`.
The slow scenario creates a warning. Reset proposals are restricted to open
demo health failures.

### 2. Investigate

Click **Investigate**. Review the incident, evidence and diagnosis source.
The demo's log rule can suggest `dependency_failure` when the model returns
`unknown` for an explicit simulated timeout. The source in the response tells
you which method supplied the category.

### 3. Approve and verify recovery

1. Click **Propose demo reset**.
2. Review the pending proposal and click **Approve reset**.
3. Click **Execute reset** and confirm.
4. Look for `succeeded` and `Demo health check passed`.
5. Click **Resolve**, then **Refresh**.

If execution fails, inspect the service and audit trail before retrying.
At most two executions are allowed per incident. The API does not run shell
commands or accept arbitrary recovery targets.

You can inspect the audit via the API using the proposal ID returned by the
dashboard. Replace the value below with that ID

```bash
export REMEDIATION_ID='paste-proposal-id-here'
curl -f "$API_URL/remediations/$REMEDIATION_ID/events" \
  -H "Authorization: Bearer $INCIDENT_OPERATOR_TOKEN"
```

Expect `pending`, `approved`, `running`, `succeeded` after a successful run.

### 4. Optional automated smoke test

On a disposable demo with no open demo incident, this script simulates a
failure, approves and executes a reset, and checks the audit trail. It creates
an incident and leaves it open for manual resolution. It needs Python 3.11+
on the host.

```bash
export INCIDENT_API_PORT=8002
source .env.operator
source .env.demo
python3 scripts/compose_smoke.py
```

Expected output is `Compose detection and approved recovery passed`.
Resolve the resulting incident in the dashboard when finished.

## Use the API

The interactive API documentation is at
[http://127.0.0.1:8002/docs](http://127.0.0.1:8002/docs). With authentication
enabled, sign in through the dashboard first or use a bearer token in an API
client. The examples below assume the variables from the walkthrough are set.

Check API liveness

```bash
curl -f "$API_URL/health"
```

List incidents

```bash
curl -f "$API_URL/incidents" \
  -H "Authorization: Bearer $INCIDENT_OPERATOR_TOKEN"
```

Send a sample observation for a separate service

```bash
curl -f -X POST "$API_URL/observations" \
  -H "Authorization: Bearer $INCIDENT_OPERATOR_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"service":"sample-api","healthy":false,"latency_ms":120}'
```

The response includes a finding and incident ID. This sample service cannot
be reset by the demo executor. Repeat reports update the matching open incident.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | API liveness |
| POST | `/observations` | Submit a health observation |
| GET | `/incidents` | List incidents |
| GET | `/incidents/{id}` | Inspect one incident |
| POST | `/incidents/{id}/evidence` | Add a JSON log message |
| POST | `/incidents/{id}/investigations` | Create a saved investigation |
| GET | `/incidents/{id}/investigations/latest` | Read the latest investigation |
| POST | `/incidents/{id}/remediations` | Propose a demo reset |
| POST | `/remediations/{id}/approve` | Approve a proposal |
| POST | `/remediations/{id}/execute` | Execute and verify an approved reset |
| GET | `/remediations/{id}/events` | Read the audit trail |
| POST | `/incidents/{id}/resolve` | Resolve an incident manually |

For manual evidence, send JSON such as `{"message":"Upstream connection timed out"}`
to the evidence endpoint with the bearer token and `Content-Type: application/json`.
Remove secrets and personal data before submitting logs.

## Monitor another local service

The collector can poll a service you control. Its health URL should return
HTTP 2xx when healthy and a non-2xx status when unhealthy. This example assumes
your service is already listening at `http://127.0.0.1:9000/health` and the
Compose API is running on port 8002.

Install just the Python environment using the commands in
[step 1 of the non-Docker setup](#run-without-docker). Leave Compose running.
Then open a terminal in the project folder

```bash
source .venv/bin/activate
source .env.operator
python -m incident_response.collector \
  --service billing-api \
  --health-url http://127.0.0.1:9000/health \
  --api-url http://127.0.0.1:8002
```

Replace the service name and health URL with yours. The collector runs on
the host, so the URL must be reachable from that host. Leave it running and
look for the service in the dashboard after a failure. Stop it with Ctrl+C.

This collector submits health observations. You can add sanitized logs
through the evidence endpoint described above. The built-in automatic log
fetcher and reset action are for the demo service. Custom services have no
automated recovery action.

## Run without Docker

Use this mode for development. Do not run it on the same host ports as the
Compose stack. Stop Compose with `docker compose down` first if needed.

### 1. Install Python dependencies

Use Python 3.11 or newer. From the project folder

```bash
python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.lock
python -m pip install --no-deps -e .
```

Create the token files using [step 2](#2-create-private-tokens) if they do not
already exist. Open three terminals in the project folder.

### 2. Start the API in terminal 1

```bash
source .venv/bin/activate
source .env.operator
source .env.demo
export INCIDENT_REQUIRE_AUTH=1
python -m uvicorn incident_response.api:app --host 127.0.0.1 --port 8000
```

### 3. Start the demo in terminal 2

```bash
source .venv/bin/activate
source .env.demo
export DEMO_REQUIRE_AUTH=1
python -m uvicorn incident_response.demo_service:app --host 127.0.0.1 --port 8001
```

### 4. Start the collector in terminal 3

```bash
source .venv/bin/activate
source .env.operator
source .env.demo
python -m incident_response.collector \
  --log-url http://127.0.0.1:8001/demo/logs --authenticated-demo-logs
```

Open [http://127.0.0.1:8000/dashboard](http://127.0.0.1:8000/dashboard).
For the walkthrough above, use `API_URL=http://127.0.0.1:8000` in the command
terminal instead of port 8002. Keep the token variables loaded. The scenario
and dashboard steps otherwise work the same way. Stop each process with
Ctrl+C when done.

Local mode stores data in `data/incidents.sqlite3` by default. Set
`INCIDENT_DB_PATH` before starting the API to use another file. Compose
uses a separate named volume.

## Optional local AI

Docker mode uses rules by default. Its containers do not connect to the
Ollama server on your Mac. To try Ollama, use the [non-Docker setup](#run-without-docker).

1. Install [Ollama](https://docs.ollama.com/quickstart) and start its service.
2. Check installed models with `ollama list`. Download a model if needed, for
   example with `ollama pull llama3.2:latest`.
3. In terminal 1, stop the API with Ctrl+C and restart it with the model name

```bash
source .venv/bin/activate
source .env.operator
source .env.demo
export INCIDENT_REQUIRE_AUTH=1
export INCIDENT_OLLAMA_MODEL='llama3.2:latest'
python -m uvicorn incident_response.api:app --host 127.0.0.1 --port 8000
```

4. Click **Investigate** on an incident. Check the diagnosis source, evidence
   IDs and model name. If inference fails, the API falls back to rules.

Use the exact name shown by `ollama list`. Model output is checked against
recognizable evidence signals. These checks are heuristic and can miss valid
signals or accept misleading text. Model output cannot approve a reset.

## Tests and evaluation

From the project folder, with the Python environment installed

```bash
.venv/bin/python -m pytest -v
```

The test suite includes API, storage, authentication and in-process workflow
tests. The Compose smoke test above exercises the running containers.

Run the deterministic baseline

```bash
.venv/bin/python -m incident_response.evaluation --fixtures eval/incidents.json
```

Evaluate a local Ollama model

```bash
.venv/bin/python -m incident_response.evaluation \
  --fixtures eval/release_holdout.json --model llama3.2:latest
```

The report includes category accuracy, a confusion count and case results.
Errors count as incorrect. These small synthetic sets are development
examples. The release set informed later changes, so its score is not an
unbiased estimate. Use independently labelled incidents for a fresh review.

GitHub Actions is configured to run tests, evaluate the baseline and smoke
test Compose. Review the workflow result in the repository's **Actions** tab
after pushing to GitHub. See [release review](docs/release-review.md).

## Troubleshooting

| Problem | What to check |
|---|---|
| `zsh: command not found: docker` | Start Docker Desktop, reopen the terminal and check PATH using the installation section. |
| Cannot connect to Docker daemon | Start Docker Desktop and wait for it to finish starting. Run `docker info`. |
| Port already in use | Use another API host port with `export INCIDENT_API_PORT=8002`. Port 8001 is still needed for the demo. |
| Compose says a token variable is missing | Run `source .env.operator` and `source .env.demo` in the same terminal as Compose. |
| Login says invalid token | Copy only the value after `=` in `.env.operator`. Restart the API with the same file if the token changed. |
| Demo request returns 403 | Load `.env.demo` and include the `X-Demo-Token` header shown in the walkthrough. |
| No incident appears | Check `docker compose logs --tail=30 collector`, wait one poll interval and click Refresh. |
| Recovery fails | Check `docker compose logs --tail=50 api demo-service` and the remediation events. Both services must use the same demo token. |
| AI source is rules or baseline | In non-Docker mode, check `ollama list`, the model name and the API's `INCIDENT_OLLAMA_MODEL` setting. |

## Configuration reference

| Setting | Purpose |
|---|---|
| `INCIDENT_API_PORT` | Compose host port for the API, default 8000. |
| `INCIDENT_OPERATOR_TOKEN` | Shared API and dashboard credential, at least 32 characters. |
| `DEMO_REMEDIATION_TOKEN` | Separate credential for demo controls and reset. |
| `INCIDENT_DB_PATH` | SQLite path for a host-run API. Compose uses its volume. |
| `INCIDENT_REQUIRE_AUTH=1` | Fail closed if the host-run API has no operator token. |
| `DEMO_REQUIRE_AUTH=1` | Require the demo token for host-run demo controls and logs. |
| `INCIDENT_OLLAMA_MODEL` | Optional model name for the host-run API. |
| `INCIDENT_SECURE_COOKIE=1` | Mark session cookies secure when using HTTPS. |

The token files contain shell exports. Source them in each terminal that
needs the values. Do not paste their contents into issue reports.

## Security and data

- Compose publishes ports on `127.0.0.1` only. Keep them local.
- The shared operator token grants API access. The separate demo token grants
  access to demo controls. Do not commit or share either file.
- If a token leaks, stop the stack, replace that token in its private file,
  source the file and recreate affected containers. Changing the operator token
  invalidates existing signed sessions.
- Compose keeps incidents in the `incident-data` volume. `docker compose down`
  preserves it. Removing volumes deletes stored incident and audit history.
- The local development API can run without authentication if you omit the
  token and `INCIDENT_REQUIRE_AUTH`. The recommended commands enable it.
- A shared deployment needs individual identities, role-based authorization,
  HTTPS, centralized rate limiting, secret management and operational review.
  The included demo is not a production remediation system.

## Project files

| Path | Purpose |
|---|---|
| `src/incident_response/` | API, collector, demo, authentication and recovery code |
| `tests/` | Automated tests |
| `eval/` | Synthetic diagnosis evaluation cases |
| `scripts/compose_smoke.py` | Local Compose workflow smoke test |
| `Dockerfile`, `compose.yaml` | Container build and service configuration |
| `.github/workflows/ci.yml` | Continuous integration |
| [Architecture](docs/architecture.md) | Design and implementation decisions |
| [Roadmap](docs/roadmap.md) | Milestones and remaining work |
| [Release review](docs/release-review.md) | Verification results and limitations |
