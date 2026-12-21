"""Deterministic detection rules for service health observations."""

from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True)
class Observation:
    service: str
    healthy: bool
    latency_ms: float

    def __post_init__(self) -> None:
        if not self.service.strip():
            raise ValueError("Service name must not be empty")
        if not 0 <= self.latency_ms < float("inf"):
            raise ValueError("Latency must be finite and non-negative")


@dataclass(frozen=True)
class Finding:
    service: str
    severity: Severity
    reason: str


def detect(observation: Observation, *, latency_limit_ms: float = 1000) -> Finding | None:
    if not 0 < latency_limit_ms < float("inf"):
        raise ValueError("Latency limit must be finite and positive")
    if not observation.healthy:
        return Finding(observation.service, Severity.CRITICAL, "Health check failed")
    if observation.latency_ms > latency_limit_ms:
        return Finding(observation.service, Severity.WARNING, "Latency threshold exceeded")
    return None
