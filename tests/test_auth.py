"""Unit tests for the optional GraphQL Basic auth (src/auth.py).

Run from the repo root:

    python -m unittest discover -s tests

Needs only the `starlette` dependency (already in requirements.txt) plus the
stdlib. It does not import the full app, so no Ice runtime is required.
"""

import asyncio
import base64
import os
import sys
import unittest
from pathlib import Path

# Make src/ importable without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from auth import (  # noqa: E402
    BasicAuthMiddleware,
    basic_auth_ok,
    get_basic_auth_credentials,
    header_from_scope,
)

USER = "bot"
PASSWORD = "s3cret"


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


class BasicAuthOkTests(unittest.TestCase):
    def test_correct_credentials(self):
        self.assertTrue(basic_auth_ok(_basic(USER, PASSWORD), USER, PASSWORD))

    def test_wrong_password(self):
        self.assertFalse(basic_auth_ok(_basic(USER, "nope"), USER, PASSWORD))

    def test_wrong_user(self):
        self.assertFalse(basic_auth_ok(_basic("mallory", PASSWORD), USER, PASSWORD))

    def test_missing_header(self):
        self.assertFalse(basic_auth_ok(None, USER, PASSWORD))

    def test_non_basic_scheme(self):
        self.assertFalse(basic_auth_ok("Bearer abc", USER, PASSWORD))

    def test_malformed_base64(self):
        self.assertFalse(basic_auth_ok("Basic !!not-base64", USER, PASSWORD))

    def test_no_colon(self):
        # "onlyuser" decodes to user="onlyuser", password="" -> fails.
        header = "Basic " + base64.b64encode(b"onlyuser").decode()
        self.assertFalse(basic_auth_ok(header, USER, PASSWORD))


class HeaderFromScopeTests(unittest.TestCase):
    def test_extracts_authorization(self):
        header = _basic(USER, PASSWORD)
        scope = {"headers": [(b"host", b"x"), (b"authorization", header.encode())]}
        self.assertEqual(header_from_scope(scope), header)

    def test_missing_returns_none(self):
        self.assertIsNone(header_from_scope({"headers": []}))


class MiddlewareTests(unittest.TestCase):
    def _run(self, scope, header=None):
        """Drive the middleware once; return (app_calls, sent_messages)."""
        calls = {"app": 0}
        sent = []

        async def app(scope, receive, send):
            calls["app"] += 1

        async def send(message):
            sent.append(message)

        async def receive():
            return {}

        if header is not None:
            scope = {**scope, "headers": [(b"authorization", header.encode())]}
        scope.setdefault("headers", [])

        mw = BasicAuthMiddleware(app, user=USER, password=PASSWORD)
        asyncio.run(mw(scope, receive, send))
        return calls["app"], sent

    def test_http_authorized_passes_through(self):
        app_calls, _ = self._run({"type": "http"}, header=_basic(USER, PASSWORD))
        self.assertEqual(app_calls, 1)

    def test_http_unauthorized_returns_401(self):
        app_calls, sent = self._run({"type": "http"})
        self.assertEqual(app_calls, 0)
        start = next(m for m in sent if m["type"] == "http.response.start")
        self.assertEqual(start["status"], 401)
        self.assertIn(b"www-authenticate", dict(start["headers"]))

    def test_websocket_unauthorized_closes_4401(self):
        app_calls, sent = self._run({"type": "websocket"})
        self.assertEqual(app_calls, 0)
        self.assertEqual(sent, [{"type": "websocket.close", "code": 4401}])

    def test_websocket_authorized_passes_through(self):
        app_calls, _ = self._run({"type": "websocket"}, header=_basic(USER, PASSWORD))
        self.assertEqual(app_calls, 1)

    def test_other_scopes_pass_through(self):
        app_calls, _ = self._run({"type": "lifespan"})
        self.assertEqual(app_calls, 1)


class CredentialsFromEnvTests(unittest.TestCase):
    def setUp(self):
        self._saved = {
            k: os.environ.get(k)
            for k in ("GRAPHQL_BASIC_AUTH_USER", "GRAPHQL_BASIC_AUTH_PASSWORD")
        }

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_both_set(self):
        os.environ["GRAPHQL_BASIC_AUTH_USER"] = USER
        os.environ["GRAPHQL_BASIC_AUTH_PASSWORD"] = PASSWORD
        self.assertEqual(get_basic_auth_credentials(), (USER, PASSWORD))

    def test_only_one_set_returns_none(self):
        os.environ["GRAPHQL_BASIC_AUTH_USER"] = USER
        os.environ.pop("GRAPHQL_BASIC_AUTH_PASSWORD", None)
        self.assertIsNone(get_basic_auth_credentials())

    def test_neither_set_returns_none(self):
        os.environ.pop("GRAPHQL_BASIC_AUTH_USER", None)
        os.environ.pop("GRAPHQL_BASIC_AUTH_PASSWORD", None)
        self.assertIsNone(get_basic_auth_credentials())


if __name__ == "__main__":
    unittest.main()
