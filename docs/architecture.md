# Architecture

## Goal

Observe a small application, identify incidents, collect evidence, and execute
only explicitly permitted recovery actions. Keep a record of the outcome.

## Components

- **Ingestion** receives service health observations. The first version accepts
  HTTP requests. A periodic collector can be added later.
- **Detection** applies deterministic rules to observations. The domain module
  has no dependency on the web framework.
- **Investigation** will gather relevant logs and metrics. An optional LLM can
  summarize evidence and propose an action. Its output is untrusted.
- **Policy** will validate proposals against an allowlist and approval rules.
- **Executor** will implement narrowly scoped recovery actions. It will never
  accept arbitrary shell commands from a model.
- **Verification** will check service health after an action and record the result.
- **Storage** will persist incidents, approvals and audit events. Start with
  SQLite for local development and evaluate PostgreSQL when concurrency requires it.

## Planned flow

```mermaid
flowchart TD
    A[Observations] --> B[Detection]
    B --> C[Investigation]
    C --> D[Policy and approval]
    D --> E[Restricted executor]
    E --> F[Verification]
    F --> G[Audit history]
```

## Design decisions

Use Python and FastAPI for the API. Keep detection independent of transport.
Begin with deterministic rules so behavior can be tested before introducing
an LLM. Restrict the demo executor to a disposable local service. Require
explicit approval for disruptive actions and cap retries. Store secrets outside
source control.

The API is a local development prototype. Authentication and authorization are
required before exposing it to other users or connecting it to real services.

## Milestones

1. Validate observations and return deterministic findings through HTTP.
2. Persist incidents and deduplicate repeated observations.
3. Add a disposable demo service and a health collector.
4. Add evidence collection and a restricted restart action with approval,
   retry limits, audit records and post-action verification.
5. Add evidence snapshots and optional LLM summaries with citation validation.
6. Add a local operator console and token-based access control.

## Current checkpoint

The local prototype includes operator access, a console, automatic demo log
collection and labelled diagnosis evaluation. The collector sends bounded
log batches during findings. The API deduplicates events per incident and
includes recent logs in investigation snapshots. A fixed category classifier
uses either a deterministic baseline or optional Ollama inference.

The seven synthetic evaluation cases measure exact category agreement.
The baseline scores 7/7 on these examples. Model inference and live log transfer
still require verification on the user's Mac. These examples do not establish
production accuracy.

The API remains open in local development mode when no operator token is set.
The demo service is local-only. Shared deployment requires individual identities,
roles, HTTPS, rate limiting and stronger secret management. The Starlette
test-client deprecation warning remains.

## Classifier prompt revision

The first user-run llama3.2 evaluation returned unknown for all seven cases
(2/7 overall and 0/5 specific categories). The prompt now defines the categories
and distinguishes observed signals from proven root causes. Added known-category
accuracy and unknown prediction counts. Retest on the user's Ollama instance;
no improved model score has been verified yet.

The second user-run evaluation scored 5/7 overall and 5/5 specific categories.
Both ambiguous cases were incorrectly labelled latency. The prompt now
requires explicit timing evidence for latency. This revision needs retesting
on the user's Ollama instance and on independent held-out cases.

The user reran the guarded llama3.2 evaluation and reported 7/7 on the
seven synthetic cases. This is a local smoke test and includes examples used
during prompt refinement. The opt-in .env.ai selects the installed model for
the console. Independent held-out evaluation and live console inference remain
to be verified.

## Evidence presentation

A live console review exposed unsupported latency trend claims despite valid
citation IDs. The model now selects evidence IDs, and the server renders
recorded values using fixed templates. This prevents generated trend claims
in the summary. Log messages remain untrusted source text. Existing saved
investigations retain their original content.

## Failure scenarios and workflow tests

The demo supports dependency timeouts, simulated resource pressure, slow
responses and healthy operation. The workflow tests exercise API persistence,
approval, restricted recovery and audit transitions using an in-process
transport. Live recovery was also verified by the user through the console.
See [roadmap](roadmap.md) for the remaining release work.

## Demo diagnosis fallback

If Ollama returns unknown, exact messages emitted by the demo failure
scenarios can supply a suggested category. Conflicting demo signals leave the
model's unknown result unchanged. The result records `demo_log_rule` and the
model's original category. This is a local demonstration heuristic. Logs
remain untrusted, and the rule cannot authorize remediation.

## Container packaging

Compose runs the API, demo service and collector on an internal service
network. The API uses the fixed demo-service address only when
INCIDENT_COMPOSE_DEMO is enabled. Host ports bind to loopback, and SQLite
persists in a named volume. Operator and demo tokens are supplied through the
environment. The local Ollama endpoint is disabled in Compose by default.

CI is configured to build and smoke test the stack. Docker was unavailable in
the development tool environment, so image build and Compose execution remain
unverified there.
