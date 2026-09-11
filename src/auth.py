"""Optional HTTP Basic auth for the GraphQL API.

Enabled only when BOTH GRAPHQL_BASIC_AUTH_USER and GRAPHQL_BASIC_AUTH_PASSWORD
are set; otherwise the API stays open. Implemented as raw ASGI middleware so it
guards BOTH plain HTTP (queries/mutations) and the WebSocket upgrade used by
subscriptions; a Starlette @app.middleware("http") only sees http scopes and
would leave the subscription WebSocket unauthenticated.
"""

import base64
import os
import secrets

from starlette.responses import PlainTextResponse


def basic_auth_ok(header: str | None, user: str, password: str) -> bool:
    """True if an Authorization header carries the expected Basic credentials."""
    if not header or not header.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(header[len("Basic "):]).decode("utf-8")
    except Exception:
        return False
    got_user, _, got_password = decoded.partition(":")
    # Constant-time compares: this is a trust boundary, avoid timing leaks.
    user_ok = secrets.compare_digest(got_user, user)
    pass_ok = secrets.compare_digest(got_password, password)
    return user_ok and pass_ok


def header_from_scope(scope) -> str | None:
    """Extract the Authorization header from an ASGI scope (bytes headers)."""
    for key, value in scope.get("headers", []):
        if key == b"authorization":
            return value.decode("latin-1")
    return None


class BasicAuthMiddleware:
    """ASGI middleware enforcing HTTP Basic on http and websocket scopes."""

    def __init__(self, app, user: str, password: str):
        self.app = app
        self.user = user
        self.password = password

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        header = header_from_scope(scope)
        if basic_auth_ok(header, self.user, self.password):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            # Reject the handshake; no HTTP body/headers to negotiate here.
            await send({"type": "websocket.close", "code": 4401})
            return
        response = PlainTextResponse(
            "Unauthorized",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="mumble-graphql"'},
        )
        await response(scope, receive, send)


def get_basic_auth_credentials() -> tuple[str, str] | None:
    """Return (user, password) if both env vars are set, else None."""
    user = os.environ.get("GRAPHQL_BASIC_AUTH_USER")
    password = os.environ.get("GRAPHQL_BASIC_AUTH_PASSWORD")
    if user and password:
        return user, password
    return None
