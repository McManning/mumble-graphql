"""Run blocking Ice calls off the event loop and translate their errors.

Every Ice proxy call is a blocking network round trip. Strawberry runs sync
resolvers directly on the asyncio event loop, so a slow Murmur would stall
every other request and subscription. `call()` runs the work in a worker
thread instead (Ice proxies are thread-safe) and turns Murmur/Ice exceptions
into GraphQL errors with a stable `extensions.code`.
"""

import asyncio
import logging
from typing import Any, Callable, TypeVar

import Ice
import MumbleServer
from graphql import GraphQLError

log = logging.getLogger(__name__)

T = TypeVar("T")

# Murmur exception -> (code, message). Checked in order, so subclasses first.
_SERVER_ERRORS: list[tuple[type, str, str]] = [
    (MumbleServer.InvalidSessionException, "NOT_FOUND", "User session not found."),
    (MumbleServer.InvalidChannelException, "NOT_FOUND", "Channel not found."),
    (MumbleServer.InvalidUserException, "NOT_FOUND", "Registered user not found."),
    (MumbleServer.InvalidServerException, "NOT_FOUND", "Server not found."),
    (MumbleServer.ServerBootedException, "SERVER_NOT_RUNNING", "Server is not running."),
    (MumbleServer.NestingLimitException, "BAD_REQUEST", "Channel nesting limit reached."),
    (MumbleServer.InvalidInputDataException, "BAD_REQUEST", "Invalid input."),
    (MumbleServer.InvalidTextureException, "BAD_REQUEST", "Invalid texture."),
    (MumbleServer.InvalidListenerException, "BAD_REQUEST", "Invalid channel listener."),
    (MumbleServer.WriteOnlyException, "FORBIDDEN", "This value is write-only."),
    (MumbleServer.InvalidSecretException, "MUMBLE_UNAVAILABLE", "Mumble rejected the Ice secret."),
]


def error(message: str, code: str) -> GraphQLError:
    return GraphQLError(message, extensions={"code": code})


def not_found(kind: str, id: Any) -> GraphQLError:
    return error(f"{kind} {id} not found.", "NOT_FOUND")


def unavailable() -> GraphQLError:
    return error("Mumble server is unavailable.", "MUMBLE_UNAVAILABLE")


def translate(e: Exception) -> Exception:
    """Map a Murmur/Ice exception to a GraphQLError. Other exceptions pass through."""
    if isinstance(e, GraphQLError):
        return e

    for exc_type, code, message in _SERVER_ERRORS:
        if isinstance(e, exc_type):
            return error(message, code)

    if isinstance(e, MumbleServer.ServerException):
        log.warning("Murmur server error: %r", e)
        return error("Mumble server error.", "MUMBLE_ERROR")

    if isinstance(e, Ice.InvocationTimeoutException):
        # Ice.Default.InvocationTimeout elapsed (see MumbleClient.connect).
        log.warning("Ice call timed out: %r", e)
        return error("Mumble server did not respond in time.", "MUMBLE_UNAVAILABLE")

    if isinstance(e, Ice.Exception):
        # Connection refused/lost, etc.
        log.warning("Ice error: %r", e)
        return unavailable()

    return e


async def call(fn: Callable[..., T], *args: Any) -> T:
    """Run a blocking function (usually an Ice proxy method) in a worker thread."""
    try:
        return await asyncio.to_thread(fn, *args)
    except Exception as e:
        translated = translate(e)
        if translated is e:
            raise
        raise translated from e


async def call_or_none(missing: tuple[type, ...], fn: Callable[..., T], *args: Any) -> T | None:
    """Like call(), but return None if fn raises one of the `missing` exceptions.

    For lookups where "doesn't exist" should be a null result, not an error.
    """
    def run():
        try:
            return fn(*args)
        except missing:
            return None

    return await call(run)
