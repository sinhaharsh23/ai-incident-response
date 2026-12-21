# Project roadmap

Estimated completion is **95%** for the planned local portfolio release.
This planning estimate counts nine milestones and half of milestone 10. Docker builds and service health were verified by the user. Final release checks remain pending. The estimate does not measure production readiness.

| Milestone | Status |
|---|---|
| 1. Detection and observation API | Complete |
| 2. Persistent incidents and deduplication | Complete |
| 3. Health collector and demo service | Complete |
| 4. Approval, restricted recovery and audit | Complete |
| 5. Evidence snapshots and optional Ollama diagnosis | Complete |
| 6. Local operator console and token access | Complete |
| 7. Automatic demo logs and labelled evaluation | Complete |
| 8. Failure scenarios and integration tests | Complete |
| 9. Reproducible packaging, CI and deployment checks | Implemented; local Docker build verified, CI run pending |
| 10. Release review, held-out evaluation and security hardening | In progress |

The local workflow and recovery audit were verified by the user. Integration
tests use in-process HTTP and a substituted recovery transport. Broader
deployment requires individual operator identities, authorization, HTTPS,
rate limiting, secret management and operational review.

The user confirmed the Compose recovery smoke test passed. The initial
release evaluation scored 9/12 with llama3.2. Evidence checks were then
extended and need fresh verification. The reviewed cases are now development
examples. See release-review.md for limitations.
