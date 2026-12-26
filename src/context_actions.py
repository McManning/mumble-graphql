"""Custom entries in Mumble clients' menus ("context actions").

Murmur only lets an Ice client add a context action to one connected session
at a time (`Server.addContextCallback`), and forgets it when that user
disconnects, the server stops, or our Ice connection is replaced. So this
module keeps a list of registrations and re-applies them:

- to everyone already connected, when a registration is added;
- to each user as they connect (`ServerCallback.userConnected`);
- to everyone again after the bridge reconnects to Ice (`bind`).

Every Ice call runs on one worker thread, in submission order. That keeps
register/unregister/reconnect from racing each other, and keeps blocking
calls out of Ice callback dispatch threads and the asyncio event loop.

This module deliberately doesn't import Ice so it can be unit tested without
the Ice runtime; `mumble.py` supplies the Ice-specific pieces through
`CallbackHost`.
"""

import logging
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, Protocol

log = logging.getLogger(__name__)

# Mirrors MumbleServer.ContextServer / ContextChannel / ContextUser.
CONTEXT_SERVER = 0x01
CONTEXT_CHANNEL = 0x02
CONTEXT_USER = 0x04

# Groups are read from the root channel's ACL.
ROOT_CHANNEL_ID = 0


@dataclass(frozen=True)
class UserFilter:
    """Which users see a context action.

    Each restriction is optional. With none set, everyone sees the action.
    With one or more set, a user sees it if they match ANY of them.
    """
    user_ids: Optional[frozenset[int]] = None
    # Stored casefolded: Mumble treats usernames case-insensitively.
    usernames: Optional[frozenset[str]] = None
    groups: Optional[frozenset[str]] = None

    @classmethod
    def create(
        cls,
        user_ids: Optional[Iterable[int]] = None,
        usernames: Optional[Iterable[str]] = None,
        groups: Optional[Iterable[str]] = None,
    ) -> "UserFilter":
        return cls(
            user_ids=None if user_ids is None else frozenset(int(u) for u in user_ids),
            usernames=None if usernames is None else frozenset(n.casefold() for n in usernames),
            groups=None if groups is None else frozenset(groups),
        )

    @property
    def is_open(self) -> bool:
        return self.user_ids is None and self.usernames is None and self.groups is None

    @property
    def needs_groups(self) -> bool:
        return bool(self.groups)

    def matches(self, user_id: int, name: str, groups: Iterable[str] = ()) -> bool:
        if self.is_open:
            return True
        # Anonymous users have user_id -1, which is never a registered ID.
        if self.user_ids and user_id >= 0 and user_id in self.user_ids:
            return True
        if self.usernames and name.casefold() in self.usernames:
            return True
        if self.groups and not self.groups.isdisjoint(groups):
            return True
        return False


@dataclass(frozen=True)
class ContextActionRegistration:
    server_id: str
    # The caller's action name, reported back in events.
    action: str
    # Menu label shown in the Mumble client.
    text: str
    # Bitmask of CONTEXT_* flags.
    contexts: int
    user_filter: UserFilter = field(default_factory=UserFilter)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def murmur_action(self) -> str:
        """The action name given to Murmur.

        Murmur keys callbacks per session by action name, so two subscribers
        using the same `action` would replace each other's menu entries.
        Using the registration ID keeps them apart.
        """
        return f"mumble-graphql:{self.id}"


class CallbackHost(Protocol):
    """Creates and removes ServerContextCallback servants on the Ice adapter."""

    def add(self, registration: ContextActionRegistration) -> Any:
        """Host a callback servant for this registration and return its proxy."""

    def remove(self, proxy: Any) -> None:
        """Stop hosting the servant behind `proxy`."""


class ContextActionRegistry:
    def __init__(self, get_server: Callable[[str], Any]):
        """`get_server(server_id)` returns the current ServerPrx, or None."""
        self._get_server = get_server
        # Only touched on the worker thread.
        self._registrations: dict[str, ContextActionRegistration] = {}
        self._proxies: dict[str, Any] = {}
        self._host: Optional[CallbackHost] = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="context-actions")

    # -- Public API (thread-safe; each returns a Future for the queued work) --

    def register(self, registration: ContextActionRegistration) -> Future:
        return self._submit(self._register, registration)

    def unregister(self, registration_id: str) -> Future:
        return self._submit(self._unregister, registration_id)

    def bind(self, host: CallbackHost) -> Future:
        """Use a new Ice adapter (after (re)connecting) and re-apply everything."""
        return self._submit(self._bind, host)

    def unbind(self) -> Future:
        """Forget the Ice adapter (on disconnect). Registrations are kept."""
        return self._submit(self._unbind)

    def user_connected(self, server_id: str, user: Any) -> Future:
        return self._submit(self._user_connected, str(server_id), user)

    def shutdown(self):
        self._executor.shutdown(wait=False, cancel_futures=True)

    # -- Worker thread --

    def _submit(self, fn, *args) -> Future:
        def run():
            try:
                fn(*args)
            except Exception:
                # Never let one failure stop later work in the queue.
                log.exception("Context action task %s failed", fn.__name__)

        return self._executor.submit(run)

    def _register(self, registration: ContextActionRegistration):
        self._registrations[registration.id] = registration
        self._install(registration)

    def _unregister(self, registration_id: str):
        registration = self._registrations.pop(registration_id, None)
        proxy = self._proxies.pop(registration_id, None)
        if registration is None or proxy is None:
            return

        server = self._get_server(registration.server_id)
        if server is not None:
            try:
                # Removes the entry from every session's menu.
                server.removeContextCallback(proxy)
            except Exception as e:
                # e.g. the server stopped, which already dropped it.
                log.debug("removeContextCallback failed: %r", e)

        host = self._host
        if host is not None:
            try:
                host.remove(proxy)
            except Exception as e:
                log.debug("Removing context callback servant failed: %r", e)

    def _bind(self, host: CallbackHost):
        self._host = host
        # Proxies from an old adapter died with its communicator.
        self._proxies = {}
        for registration in list(self._registrations.values()):
            self._install(registration)

    def _unbind(self):
        self._host = None
        self._proxies = {}

    def _user_connected(self, server_id: str, user: Any):
        server = self._get_server(server_id)
        if server is None:
            return
        for registration in list(self._registrations.values()):
            if registration.server_id == server_id:
                proxy = self._proxies.get(registration.id)
                if proxy is not None:
                    self._apply(server, registration, proxy, [user], _GroupLookup(server))

    def _install(self, registration: ContextActionRegistration):
        """Host the callback and add it for everyone currently connected."""
        if self._host is None:
            return  # Not connected; bind() will install it later.

        proxy = self._host.add(registration)
        self._proxies[registration.id] = proxy

        server = self._get_server(registration.server_id)
        if server is None:
            return
        try:
            users = server.getUsers().values()
        except Exception as e:
            # Typically ServerBootedException. userConnected covers it later.
            log.debug("Can't list users on server %s: %r", registration.server_id, e)
            return

        self._apply(server, registration, proxy, users, _GroupLookup(server))

    def _apply(self, server, registration: ContextActionRegistration, proxy, users, groups: "_GroupLookup"):
        user_filter = registration.user_filter
        for user in users:
            user_groups = groups.for_user(user.userid) if user_filter.needs_groups else ()
            if not user_filter.matches(user.userid, user.name, user_groups):
                continue
            try:
                server.addContextCallback(
                    user.session,
                    registration.murmur_action,
                    registration.text,
                    proxy,
                    registration.contexts,
                )
            except Exception as e:
                # e.g. the user disconnected in the meantime.
                log.debug("addContextCallback for session %s failed: %r", user.session, e)


class _GroupLookup:
    """Root-channel ACL group membership, fetched at most once per task."""

    def __init__(self, server):
        self._server = server
        self._members: Optional[dict[int, set[str]]] = None

    def for_user(self, user_id: int) -> set[str]:
        # ACL groups only list registered users.
        if user_id < 0:
            return set()
        if self._members is None:
            self._members = self._load()
        return self._members.get(user_id, set())

    def _load(self) -> dict[int, set[str]]:
        try:
            _acls, groups, _inherit = self._server.getACL(ROOT_CHANNEL_ID)
        except Exception as e:
            log.warning("Can't read root channel ACL groups: %r", e)
            return {}

        members: dict[int, set[str]] = {}
        for group in groups:
            for user_id in group.members:
                members.setdefault(user_id, set()).add(group.name)
        return members
