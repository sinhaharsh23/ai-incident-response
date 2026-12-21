"""Browser session routes and access control for the local API."""

import base64
import hashlib
import os
import re
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from incident_response.auth import (
    COOKIE, SESSION_SECONDS, LoginLimiter, bearer_valid, create_session, matches,
    operator_token, same_origin, session_valid,
)
from incident_response.dashboard import DASHBOARD_PAGE, LOGIN_PAGE


def page_policy(page: str) -> str:
    def hashes(tag: str) -> str:
        contents = re.findall(rf"<{tag}>(.*?)</{tag}>", page, flags=re.DOTALL)
        return " ".join(
            "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"
            for text in contents
        ) or "'none'"

    return (f"default-src 'self'; script-src {hashes('script')}; "
            f"style-src {hashes('style')}; connect-src 'self'; "
            "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")


def install_operator_routes(app: FastAPI) -> None:
    limiter = LoginLimiter()
    @app.middleware("http")
    async def access_control(request: Request, call_next):
        token = operator_token()
        path = request.url.path
        public = {"/health", "/login", "/session"}
        if os.environ.get("INCIDENT_REQUIRE_AUTH") == "1" and not token:
            return JSONResponse({"detail": "Operator authentication is required"}, status_code=503)
        if token and len(token) < 32:
            return JSONResponse({"detail": "Operator token must be at least 32 characters"}, status_code=503)
        if token and path not in public:
            if bearer_valid(request, token):
                pass
            elif session_valid(request, token):
                if request.method not in {"GET", "HEAD", "OPTIONS"} and not same_origin(request):
                    return JSONResponse({"detail": "Origin check failed"}, status_code=403)
            elif path == "/dashboard":
                return RedirectResponse("/login", status_code=303)
            else:
                return JSONResponse({"detail": "Authentication required"}, status_code=401)
        response = await call_next(request)
        if path in {"/dashboard", "/login", "/session", "/session/logout"}:
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "same-origin"
            if path in {"/dashboard", "/login"}:
                page = DASHBOARD_PAGE if path == "/dashboard" else LOGIN_PAGE
                response.headers["Content-Security-Policy"] = page_policy(page)
        return response

    def require_token() -> str:
        token = operator_token()
        if not token or len(token) < 32:
            raise HTTPException(status_code=503, detail="Configure INCIDENT_OPERATOR_TOKEN first")
        return token

    @app.get("/login", response_class=HTMLResponse, include_in_schema=False)
    def login_page():
        require_token()
        return LOGIN_PAGE

    @app.post("/session", include_in_schema=False)
    async def login(request: Request):
        token = require_token()
        if not same_origin(request):
            raise HTTPException(status_code=403, detail="Origin check failed")
        client = request.client.host if request.client else "unknown"
        if not limiter.allowed(client):
            raise HTTPException(status_code=429, detail="Too many login attempts",
                                headers={"Retry-After": "60"})
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 4096:
                raise HTTPException(status_code=413, detail="Request too large")
        try:
            fields = parse_qs(body.decode(), max_num_fields=5)
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Invalid form") from exc
        if not matches(fields.get("token", [""])[0], token):
            limiter.failure(client)
            raise HTTPException(status_code=401, detail="Invalid operator token")
        limiter.clear(client)
        response = RedirectResponse("/dashboard", status_code=303)
        response.set_cookie(
            COOKIE, create_session(token), max_age=SESSION_SECONDS, httponly=True,
            samesite="strict", secure=os.environ.get("INCIDENT_SECURE_COOKIE") == "1",
            path="/",
        )
        return response

    @app.post("/session/logout", include_in_schema=False)
    def logout():
        response = JSONResponse({"status": "signed out"})
        response.delete_cookie(COOKIE, path="/")
        return response

    @app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
    def dashboard(request: Request):
        token = require_token()
        if not session_valid(request, token):
            return RedirectResponse("/login", status_code=303)
        return HTMLResponse(DASHBOARD_PAGE)
