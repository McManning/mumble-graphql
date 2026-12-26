import logging
import os
import threading
import Ice
import MumbleServer
from schema_types import ChannelChangeEvent, ChannelChangeType, ContextActionEvent, TextMessageEvent, UserChangeEvent, UserChangeType
from events import text_message_events, user_change_events, channel_change_events, context_action_events
from context_actions import ContextActionRegistration, ContextActionRegistry
from ice_calls import not_found, unavailable
from textures import invalidate_texture_cache

log = logging.getLogger(__name__)


class MetaCallback(MumbleServer.MetaCallback):
    def __init__(self, client: "MumbleClient", adapter):
        self._client = client
        self._adapter = adapter

    def started(self, server, current=None):
        """ Called when a server is started.

        The server is up and running when this event is sent,
        so all methods that need a running server will work.
        """
        # Murmur drops a server's callbacks when it stops, so (re)attach here.
        # The server may also be new since we connected, so track it too.
        server_id = self._client.track_server(server)
        self._client.attach_server_callback(self._adapter, server, server_id)

    def stopped(self, server, current=None):
        """ Called when a server is stopped.

        The server is already stopped when this event is sent,
        so no methods that need a running server will work.
        """
        pass


class ContextActionCallback(MumbleServer.ServerContextCallback):
    """Receives clicks on one context action registration's menu entry."""

    def __init__(self, client: "MumbleClient", registration: ContextActionRegistration):
        self._client = client
        self._registration = registration

    def contextAction(self, action, usr, session, channelid, current=None):
        # Murmur removes a callback that raises, so never let anything escape.
        try:
            server_id = self._registration.server_id
            server = self._client.servers.get(server_id)
            if server is None:
                return
            context_action_events.publish(ContextActionEvent(
                self._registration, usr, session, channelid, server, server_id))
        except Exception:
            log.exception("Error handling context action %s", action)


class _AdapterCallbackHost:
    """Hosts ContextActionCallback servants on one Ice object adapter."""

    def __init__(self, client: "MumbleClient", adapter):
        self._client = client
        self._adapter = adapter

    def add(self, registration: ContextActionRegistration):
        return MumbleServer.ServerContextCallbackPrx.uncheckedCast(
            self._adapter.addWithUUID(ContextActionCallback(self._client, registration))
        )

    def remove(self, proxy):
        self._adapter.remove(proxy.ice_getIdentity())


class ServerCallback(MumbleServer.ServerCallback):
    """Callback for Murmur server events for a distinct server"""
    _server: MumbleServer.ServerPrx
    _server_id: str

    def __init__(self, client: "MumbleClient", server: MumbleServer.ServerPrx, server_id: str):
        self._client = client
        self._server = server
        # Captured once so events still know their server after it stops.
        self._server_id = server_id

    def _publish_user(self, change_type: UserChangeType, user):
        user_change_events.publish(
            UserChangeEvent(change_type, user, self._server, self._server_id)
        )

    def _publish_channel(self, change_type: ChannelChangeType, channel):
        channel_change_events.publish(
            ChannelChangeEvent(change_type, channel, self._server, self._server_id)
        )

    def _invalidate_texture(self, user):
        # Textures only exist for registered users. They may have changed
        # their avatar, so make the next `User.texture` re-fetch it.
        if user.userid >= 0:
            invalidate_texture_cache(self._server_id, user.userid)

    def userConnected(self, user, current=None):
        self._invalidate_texture(user)
        # Murmur adds context actions per session, so new users need them too.
        self._client.context_actions.user_connected(self._server_id, user)
        self._publish_user(UserChangeType.CONNECTED, user)

    def userDisconnected(self, user, current=None):
        self._publish_user(UserChangeType.DISCONNECTED, user)

    def userStateChanged(self, user, current=None):
        self._invalidate_texture(user)
        self._publish_user(UserChangeType.STATE_CHANGED, user)

    def userTextMessage(self, user, msg: MumbleServer.TextMessage, current=None):
        text_message_events.publish(
            TextMessageEvent(user, msg, self._server, self._server_id)
        )

    def channelCreated(self, channel, current=None):
        self._publish_channel(ChannelChangeType.CREATED, channel)

    def channelRemoved(self, channel, current=None):
        self._publish_channel(ChannelChangeType.REMOVED, channel)

    def channelStateChanged(self, channel, current=None):
        self._publish_channel(ChannelChangeType.STATE_CHANGED, channel)


def _identity_key(server: MumbleServer.ServerPrx) -> tuple[str, str]:
    identity = server.ice_getIdentity()
    return (identity.category, identity.name)


class MumbleClient:
    """
    Communicator to a Mumble servers using Ice.
    """
    meta: MumbleServer.MetaPrx = None
    # Server ID -> proxy. Replaced wholesale (never mutated) so request
    # threads can read it without taking the lock.
    servers: dict[str, MumbleServer.ServerPrx]
    comm: Ice.Communicator = None

    def __init__(self, host: str = 'localhost', port: int = 6502, secret: str = None):
        self.host = host
        self.port = port
        self.proxy = f'Meta:tcp -h {self.host} -p {self.port}'
        self.secret = secret
        self.servers = {}
        # Proxy identity -> server ID. Server IDs never change, so this saves
        # an id() round trip per server on every refresh.
        self._ids_by_identity: dict[tuple[str, str], str] = {}
        # connect() can be called from request handlers and the heartbeat thread.
        self._lock = threading.RLock()
        # Survives reconnects; re-applied by bind_events.
        self.context_actions = ContextActionRegistry(lambda server_id: self.servers.get(server_id))

    def connect(self):
        with self._lock:
            # Tear down any previous connection first, otherwise its callback
            # adapter stays registered and every event is delivered twice.
            self.disconnect()

            try:
                props = Ice.createProperties()
                props.setProperty('Ice.ImplicitContext', 'Shared')
                props.setProperty('Ice.Default.EncodingVersion', '1.0')
                props.setProperty('Ice.MessageSizeMax', os.environ.get(
                    'ICE_MESSAGE_SIZE_MAX', '65536'))
                # Ice waits forever by default. If Murmur hangs without closing
                # the connection, each call would hold a worker thread
                # (see ice_calls.call) indefinitely until the pool is
                # exhausted. Milliseconds; -1 disables the timeout.
                props.setProperty('Ice.Default.InvocationTimeout', os.environ.get(
                    'ICE_INVOCATION_TIMEOUT', '60000'))

                idd = Ice.InitializationData()
                idd.properties = props

                self.comm = Ice.initialize(idd)
                if self.secret:
                    self.comm.getImplicitContext().put('secret', self.secret)

                base = self.comm.stringToProxy(self.proxy)
                meta = MumbleServer.MetaPrx.checkedCast(base)
                assert meta is not None

                self.servers = self._index_servers(meta.getAllServers())
                log.info("Found %d servers", len(self.servers))

                self.bind_events(meta)
                self.meta = meta
                return self.meta

            except MumbleServer.InvalidSecretException as e:
                log.error("Invalid Ice secret: %r", e)
            except Exception as e:
                log.error("Error connecting to Mumble server: %r", e)

            self.disconnect()
            return None

    def disconnect(self):
        with self._lock:
            if self.comm is not None:
                try:
                    self.comm.destroy()
                except Exception as e:
                    log.warning("Error closing Ice communicator: %r", e)
                self.context_actions.unbind()

            self.comm = None
            self.meta = None
            self.servers = {}
            self._ids_by_identity = {}

    def is_connected(self) -> bool:
        return self.meta is not None

    def _server_id(self, server: MumbleServer.ServerPrx) -> str:
        key = _identity_key(server)
        server_id = self._ids_by_identity.get(key)
        if server_id is None:
            server_id = str(server.id())
            self._ids_by_identity[key] = server_id
        return server_id

    def _index_servers(self, servers) -> dict[str, MumbleServer.ServerPrx]:
        return {self._server_id(s): s for s in servers}

    def refresh_servers(self):
        """Re-read the server list. Also acts as a liveness check on Meta."""
        with self._lock:
            if self.meta is None:
                raise ConnectionError('Not connected to Mumble')
            self.servers = self._index_servers(self.meta.getAllServers())

    def track_server(self, server: MumbleServer.ServerPrx) -> str:
        """Add a server to `servers` if it isn't already listed. Returns its ID."""
        with self._lock:
            server_id = self._server_id(server)
            if server_id not in self.servers:
                self.servers = {**self.servers, server_id: server}
            return server_id

    def attach_server_callback(self, adapter, server: MumbleServer.ServerPrx, server_id: str):
        server_cb = MumbleServer.ServerCallbackPrx.uncheckedCast(
            adapter.addWithUUID(ServerCallback(self, server, server_id))
        )
        server.addCallback(server_cb)

    def bind_events(self, meta: MumbleServer.MetaPrx):
        adapter = self.comm.createObjectAdapterWithEndpoints(
            'Callback.Client', 'tcp')

        # Attach event handlers for "meta" events (server start/stop)
        meta_cb = MumbleServer.MetaCallbackPrx.uncheckedCast(
            adapter.addWithUUID(MetaCallback(self, adapter))
        )

        adapter.activate()
        meta.addCallback(meta_cb)

        # Attach event handlers to all already running server instances
        for server in meta.getBootedServers():
            self.attach_server_callback(adapter, server, self._server_id(server))

        # Re-add context actions; Murmur forgot them with the old connection.
        self.context_actions.bind(_AdapterCallbackHost(self, adapter))


_client = None
_client_lock = threading.Lock()


def get_mumble_client() -> MumbleClient:
    global _client
    with _client_lock:
        if _client is None:
            if os.environ.get('ICE_HOST') is None:
                raise KeyError('Missing required ICE_HOST envvar')

            _client = MumbleClient(
                host=os.environ.get('ICE_HOST'),
                port=os.environ.get('ICE_PORT') or 6502,
                secret=os.environ.get('ICE_SECRET')
            )
            if _client.connect():
                log.info("Connected to Mumble server at %s:%s", _client.host, _client.port)
            else:
                # Keep the client around; the heartbeat keeps retrying.
                log.error("Could not connect to Mumble server at %s:%s", _client.host, _client.port)

    return _client


def get_mumble_servers() -> dict[str, MumbleServer.ServerPrx]:
    """All known servers (running or not), keyed by server ID."""
    return get_mumble_client().servers


def get_mumble_server(server_id: str) -> MumbleServer.ServerPrx | None:
    return get_mumble_client().servers.get(str(server_id))


def find_mumble_server(server_id: str) -> MumbleServer.ServerPrx | None:
    """Like get_mumble_server, but raises MUMBLE_UNAVAILABLE when disconnected,
    so "no such server" and "can't reach Mumble" aren't confused."""
    server = get_mumble_server(server_id)
    if server is None and not get_mumble_client().is_connected():
        raise unavailable()
    return server


def require_mumble_server(server_id: str) -> MumbleServer.ServerPrx:
    """Like find_mumble_server, but raises a NOT_FOUND GraphQL error."""
    server = find_mumble_server(server_id)
    if server is None:
        raise not_found("Server", server_id)
    return server


def get_mumble_meta() -> MumbleServer.MetaPrx:
    """The Meta proxy exposes server-wide info (version, uptime)."""
    meta = get_mumble_client().meta
    if meta is None:
        raise unavailable()
    return meta


def mumble_heartbeat():
    """Check and refresh the Mumble server connection.

    Pings Meta rather than individual servers so a dead connection is still
    noticed when there are no servers, and refreshes the server list so
    servers created or deleted since the last check show up.
    """
    client = get_mumble_client()
    if not client.is_connected():
        log.warning("Heartbeat: Not connected, reconnecting...")
        client.connect()
        return

    try:
        client.refresh_servers()
    except Exception as e:
        log.warning("Heartbeat: %r, reconnecting...", e)
        client.connect()
