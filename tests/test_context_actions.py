"""Unit tests for context action registrations (src/context_actions.py).

Run from the repo root:

    python -m unittest discover -s tests

Uses fake server/adapter objects, so no Ice runtime is required.
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from context_actions import (  # noqa: E402
    CONTEXT_CHANNEL,
    CONTEXT_USER,
    ContextActionRegistration,
    ContextActionRegistry,
    UserFilter,
)


def user(session, userid, name):
    return SimpleNamespace(session=session, userid=userid, name=name)


def group(name, members):
    return SimpleNamespace(name=name, members=members)


class FakeServer:
    def __init__(self, users=(), groups=(), running=True):
        self.users = {u.session: u for u in users}
        self.groups = list(groups)
        self.running = running
        self.added = []      # (session, murmur_action, text, proxy, ctx)
        self.removed = []    # proxies
        self.acl_reads = 0

    def getUsers(self):
        if not self.running:
            raise RuntimeError("ServerBootedException")
        return self.users

    def getACL(self, channel_id):
        self.acl_reads += 1
        return [], self.groups, True

    def addContextCallback(self, session, action, text, proxy, ctx):
        if session not in self.users:
            raise RuntimeError("InvalidSessionException")
        self.added.append((session, action, text, proxy, ctx))

    def removeContextCallback(self, proxy):
        self.removed.append(proxy)

    def sessions_with(self, proxy):
        return sorted(s for s, _, _, p, _ in self.added if p == proxy)


class FakeHost:
    def __init__(self, name="host"):
        self.name = name
        self.hosted = []
        self.removed = []

    def add(self, registration):
        proxy = f"{self.name}:{registration.id}"
        self.hosted.append(proxy)
        return proxy

    def remove(self, proxy):
        self.removed.append(proxy)


ALICE = user(1, 10, "Alice")
BOB = user(2, 20, "Bob")
GUEST = user(3, -1, "guest")


def registration(user_filter=UserFilter(), server_id="1"):
    return ContextActionRegistration(
        server_id=server_id,
        action="summon",
        text="Summon",
        contexts=CONTEXT_USER | CONTEXT_CHANNEL,
        user_filter=user_filter,
    )


class UserFilterTests(unittest.TestCase):
    def test_open_filter_matches_everyone(self):
        f = UserFilter.create()
        self.assertTrue(f.is_open)
        self.assertTrue(f.matches(-1, "anyone"))

    def test_user_ids(self):
        f = UserFilter.create(user_ids=[10])
        self.assertTrue(f.matches(10, "Alice"))
        self.assertFalse(f.matches(20, "Bob"))

    def test_anonymous_never_matches_user_ids(self):
        self.assertFalse(UserFilter.create(user_ids=[-1]).matches(-1, "guest"))

    def test_usernames_case_insensitive(self):
        f = UserFilter.create(usernames=["ALICE"])
        self.assertTrue(f.matches(10, "alice"))
        self.assertFalse(f.matches(20, "Bob"))

    def test_groups(self):
        f = UserFilter.create(groups=["admin"])
        self.assertTrue(f.needs_groups)
        self.assertTrue(f.matches(10, "Alice", {"admin", "mods"}))
        self.assertFalse(f.matches(20, "Bob", {"mods"}))

    def test_any_restriction_matches(self):
        f = UserFilter.create(user_ids=[10], usernames=["bob"], groups=["admin"])
        self.assertTrue(f.matches(10, "Alice"))
        self.assertTrue(f.matches(20, "Bob"))
        self.assertTrue(f.matches(30, "Carol", {"admin"}))
        self.assertFalse(f.matches(30, "Carol", {"mods"}))

    def test_empty_lists_match_nobody(self):
        f = UserFilter.create(user_ids=[], usernames=[], groups=[])
        self.assertFalse(f.is_open)
        self.assertFalse(f.matches(10, "Alice"))


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer(
            users=[ALICE, BOB, GUEST],
            groups=[group("admin", [10]), group("mods", [20])],
        )
        self.servers = {"1": self.server}
        self.registry = ContextActionRegistry(self.servers.get)
        self.host = FakeHost()
        self.wait(self.registry.bind(self.host))

    def tearDown(self):
        self.registry.shutdown()

    def wait(self, future):
        future.result(timeout=5)

    def register(self, reg):
        self.wait(self.registry.register(reg))
        return self.host.hosted[-1]

    def test_register_adds_to_every_connected_user(self):
        reg = registration()
        proxy = self.register(reg)
        self.assertEqual(self.server.sessions_with(proxy), [1, 2, 3])
        session, action, text, _, ctx = self.server.added[0]
        self.assertEqual(action, reg.murmur_action)
        self.assertEqual(text, "Summon")
        self.assertEqual(ctx, CONTEXT_USER | CONTEXT_CHANNEL)

    def test_register_respects_user_ids_and_usernames(self):
        proxy = self.register(registration(UserFilter.create(user_ids=[10], usernames=["GUEST"])))
        self.assertEqual(self.server.sessions_with(proxy), [1, 3])

    def test_register_respects_groups(self):
        proxy = self.register(registration(UserFilter.create(groups=["mods"])))
        self.assertEqual(self.server.sessions_with(proxy), [2])
        # Fetched once for all users, not once per user.
        self.assertEqual(self.server.acl_reads, 1)

    def test_no_acl_read_without_group_filter(self):
        self.register(registration(UserFilter.create(user_ids=[10])))
        self.assertEqual(self.server.acl_reads, 0)

    def test_murmur_action_is_unique_per_registration(self):
        self.assertNotEqual(registration().murmur_action, registration().murmur_action)

    def test_user_connected_applies_matching_registrations(self):
        proxy = self.register(registration(UserFilter.create(usernames=["carol"])))
        self.assertEqual(self.server.sessions_with(proxy), [])

        carol = user(4, 40, "Carol")
        self.server.users[4] = carol
        self.wait(self.registry.user_connected("1", carol))
        self.assertEqual(self.server.sessions_with(proxy), [4])

    def test_user_connected_ignores_other_servers(self):
        proxy = self.register(registration(server_id="2"))
        self.wait(self.registry.user_connected("1", ALICE))
        self.assertEqual(self.server.sessions_with(proxy), [])

    def test_stopped_server_is_applied_on_connect(self):
        self.server.running = False
        proxy = self.register(registration())
        self.assertEqual(self.server.added, [])

        self.server.running = True
        self.wait(self.registry.user_connected("1", BOB))
        self.assertEqual(self.server.sessions_with(proxy), [2])

    def test_unregister_removes_callback_and_servant(self):
        reg = registration()
        proxy = self.register(reg)
        self.wait(self.registry.unregister(reg.id))
        self.assertEqual(self.server.removed, [proxy])
        self.assertEqual(self.host.removed, [proxy])

        # Later connections no longer get it.
        self.server.added.clear()
        self.wait(self.registry.user_connected("1", ALICE))
        self.assertEqual(self.server.added, [])

    def test_unregister_unknown_is_noop(self):
        self.wait(self.registry.unregister("nope"))
        self.assertEqual(self.server.removed, [])

    def test_rebind_reinstalls_on_new_host(self):
        reg = registration()
        self.register(reg)
        self.server.added.clear()

        self.wait(self.registry.unbind())
        new_host = FakeHost("new")
        self.wait(self.registry.bind(new_host))

        new_proxy = f"new:{reg.id}"
        self.assertEqual(new_host.hosted, [new_proxy])
        self.assertEqual(self.server.sessions_with(new_proxy), [1, 2, 3])

    def test_register_while_disconnected_installs_on_bind(self):
        self.wait(self.registry.unbind())
        reg = registration()
        self.wait(self.registry.register(reg))
        self.assertEqual(self.server.added, [])

        new_host = FakeHost("new")
        self.wait(self.registry.bind(new_host))
        self.assertEqual(self.server.sessions_with(f"new:{reg.id}"), [1, 2, 3])

    def test_failed_add_for_one_user_does_not_stop_others(self):
        # Ghost disconnects between getUsers and addContextCallback, so
        # addContextCallback raises for session 99.
        ghost = user(99, 99, "Ghost")
        self.server.getUsers = lambda: {1: ALICE, 99: ghost, 2: BOB}
        self.server.users = {1: ALICE, 2: BOB}
        proxy = self.register(registration())
        self.assertEqual(self.server.sessions_with(proxy), [1, 2])


if __name__ == "__main__":
    unittest.main()
