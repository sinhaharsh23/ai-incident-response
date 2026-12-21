# Release review

## Local portfolio scope

The Compose API requires an operator token. Demo controls and log access
require the demo token. Browser sessions use signed, expiring cookies with
same-origin checks. Login attempts are limited in process memory. Console
pages use a content security policy with hashes for their inline assets.

Local non-Compose development retains optional authentication. Bind it to
localhost. The shared tokens and in-memory limiter are intended for a single
local instance. A shared deployment still needs individual identities,
authorization, HTTPS, centralized rate limiting, secret management and review.

## Evaluation

The separate synthetic release set contains 12 cases. The local rule baseline
scored 11/12 overall and 5/6 on specific-category cases. One paraphrased latency
case was missed. This is a small developer-authored holdout, not an independent
review or a production accuracy estimate.

Run model evaluation on the Mac with Ollama available

```bash
.venv/bin/python -m incident_response.evaluation --fixtures eval/release_holdout.json --model llama3.2:latest
```

Review false positives, unknowns and evidence IDs. Do not tune against the
holdout and then treat its score as an unbiased estimate.

## Release checks

- Run the test suite.
- Rebuild Compose after loading the token files.
- Confirm the API and demo are healthy and the collector reports observations.
- Run the Compose smoke script on a disposable local demo instance.
- Review the CI result on a fresh runner.

The smoke script simulates a demo failure and performs an approved demo reset.
It creates an incident and audit history. Use only against the disposable demo.

## Review outcome

The user verified the Docker build, healthy services and the Compose recovery
smoke test. The user-run llama3.2 evaluation scored 9/12 (75%) overall and
5/6 on specific categories. Two generic cases received unsupported specific
labels and one latency case returned unknown.

Category evidence checks were subsequently extended to dependency and resource
signals as well as latency. These lexical checks can reject valid paraphrases
or accept misleading text. The reviewed set has now informed implementation
changes and is no longer an unbiased holdout. Use fresh, independently labelled
cases for a new assessment. No updated model score has been verified.

The local portfolio release is a prototype. Rebuild after the latest changes
and rerun the smoke test. Shared production deployment remains out of scope.
