"""Static Bearer token auth for HTTP/SSE MCP.

FastMCP's token verifier requires OAuth AuthSettings, which publishes
``/.well-known/oauth-protected-resource`` and points clients at a missing
authorization server. This module validates ``Authorization: Bearer`` itself
and does not advertise OAuth.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from urllib.parse import urlparse

from starlette.types import ASGIApp, Receive, Scope, Send

from eventor_mcp.config import Settings

ProtectedPath = Callable[[str], bool]


def _constant_time_equal(expected: str, received: str) -> bool:
    if len(expected) != len(received):
        return False
    return secrets.compare_digest(expected.encode("utf-8"), received.encode("utf-8"))


def bearer_token_matches(expected: str, authorization_header: str | None) -> bool:
    if not expected or not authorization_header:
        return False
    scheme, _, remainder = authorization_header.partition(" ")
    if scheme.lower() != "bearer":
        return False
    token = remainder.strip()
    if not token:
        return False
    return _constant_time_equal(expected, token)


def require_http_bearer_config(settings: Settings) -> str | None:
    """
    Return the configured Bearer token, or None for explicit loopback development.

    HTTP MCP requires EVENTOR_MCP_BEARER_TOKEN and EVENTOR_MCP_PUBLIC_URL unless
    ALLOW_INSECURE_HTTP is set.
    """

    token = settings.mcp_bearer_token.strip()
    if not token:
        if settings.allow_insecure_http:
            return None
        raise ValueError("HTTP MCP requires EVENTOR_MCP_BEARER_TOKEN and EVENTOR_MCP_PUBLIC_URL. "
                         "For loopback development only, explicitly set ALLOW_INSECURE_HTTP=true.")

    base = settings.mcp_public_url.strip().rstrip("/")
    if not base:
        raise ValueError(
            "EVENTOR_MCP_BEARER_TOKEN is set but EVENTOR_MCP_PUBLIC_URL is empty. "
            "Set the public base URL clients use as the connector origin "
            "(e.g. https://eventor.example.no), without a path."
        )

    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("EVENTOR_MCP_PUBLIC_URL must be an HTTP(S) origin without path, credentials, query or fragment")
    if parsed.scheme != "https" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("EVENTOR_MCP_PUBLIC_URL must use HTTPS for public deployments")
    return token


def streamable_http_path_requires_auth(path: str) -> bool:
    return path == "/mcp" or path.startswith("/mcp/")


def sse_path_requires_auth(path: str, mount_path: str | None = None) -> bool:
    if path == "/sse" or path.startswith("/sse/"):
        return True
    message_roots = ["/messages"]
    if mount_path and mount_path not in ("", "/"):
        message_roots.append(mount_path.rstrip("/") + "/messages")
    return any(path == root or path.startswith(root + "/") for root in message_roots)


class BearerAuthMiddleware:
    """Require a static Bearer token on MCP transport paths."""

    def __init__(self, app: ASGIApp, token: str, path_requires_auth: ProtectedPath) -> None:
        self.app = app
        self._token = token
        self._path_requires_auth = path_requires_auth

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._path_requires_auth(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        authorization = _header(scope, b"authorization")
        if bearer_token_matches(self._token, authorization):
            await self.app(scope, receive, send)
            return

        await _send_unauthorized(send)


def wrap_http_app_with_bearer(
    app: ASGIApp,
    token: str | None,
    *,
    transport: str,
    mount_path: str | None = None,
) -> ASGIApp:
    if not token:
        return app
    if transport == "sse":
        checker: ProtectedPath = lambda path: sse_path_requires_auth(path, mount_path)
    else:
        checker = streamable_http_path_requires_auth
    return BearerAuthMiddleware(app, token, checker)


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers") or []:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


async def _send_unauthorized(send: Send) -> None:
    body = {"error": "invalid_token", "error_description": "Authentication required"}
    body_bytes = json.dumps(body).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body_bytes)).encode()),
                (b"www-authenticate", b'Bearer realm="eventor-mcp"'),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body_bytes})
