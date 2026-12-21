"""Local operator sessions and optional API bearer authentication."""

import hashlib
import hmac
import os
import secrets
import time
from collections import OrderedDict
from threading import Lock
from urllib.parse import urlsplit

from fastapi import Request

COOKIE = "incident_session"
SESSION_SECONDS = 8 * 60 * 60


def operator_token() -> str | None:
    return os.environ.get("INCIDENT_OPERATOR_TOKEN") or None


def matches(value: str, expected: str) -> bool:
    return hmac.compare_digest(value.encode(), expected.encode())


def _signature(payload: str, token: str) -> str:
    return hmac.new(token.encode(), ("incident-session:" + payload).encode(),
                    hashlib.sha256).hexdigest()


def create_session(token: str) -> str:
    payload = f"{int(time.time()) + SESSION_SECONDS}.{secrets.token_hex(16)}"
    return f"{payload}.{_signature(payload, token)}"


def valid_session(value: str, token: str) -> bool:
    try:
        expires, nonce, signature = value.split(".")
        payload = f"{expires}.{nonce}"
        return int(expires) > time.time() and matches(signature, _signature(payload, token))
    except (ValueError, TypeError):
        return False


def same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        return False
    parsed = urlsplit(origin)
    return parsed.scheme == request.url.scheme and parsed.netloc == request.url.netloc


def bearer_valid(request: Request, token: str) -> bool:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return scheme.lower() == "bearer" and matches(value, token)


def session_valid(request: Request, token: str) -> bool:
    return valid_session(request.cookies.get(COOKIE, ""), token)


class LoginLimiter:
    """Bound failed login attempts per client in this process."""

    def __init__(self, limit: int = 5, window: float = 60, capacity: int = 4096):
        self.limit = limit
        self.window = window
        self.capacity = capacity
        self.attempts: OrderedDict[str, tuple[int, float]] = OrderedDict()
        self.lock = Lock()

    def allowed(self, client: str) -> bool:
        with self.lock:
            count, expires = self.attempts.get(client, (0, 0))
            return time.monotonic() >= expires or count < self.limit

    def failure(self, client: str) -> None:
        with self.lock:
            now = time.monotonic()
            count, expires = self.attempts.pop(client, (0, now + self.window))
            if now >= expires:
                count, expires = 0, now + self.window
            self.attempts[client] = (count + 1, expires)
            while len(self.attempts) > self.capacity:
                self.attempts.popitem(last=False)

    def clear(self, client: str) -> None:
        with self.lock:
            self.attempts.pop(client, None)
