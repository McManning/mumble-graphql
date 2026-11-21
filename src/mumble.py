import os
import threading
import Ice
import MumbleServer
from schema_types import ChannelChangeEvent, ChannelChangeType, TextMessageEvent, UserChangeEvent, UserChangeType
from events import text_message_events, user_change_events, channel_change_events
from textures import invalidate_texture_cache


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
        self._client.track_server(server)
        self._client.attach_server_callback(self._adapter, server)

    def stopped(self, server, current=None):
        """ Called when a server is stopped.

        The server is already stopped when this event is sent,
        so no methods that need a running server will work.
        """
        pass


class ServerContextCallback(MumbleServer.ServerContextCallback):
    """Callback for injecting additional content into the Murmur context menu"""

    def __init__(self, server):
        self.server = server

    def contextAction(self, action, p, session, channel_id):
        print(action, p)


class ServerCallback(MumbleServer.ServerCallback):
    """Callback for Murmur server events for a distinct server"""
    _server: MumbleServer.ServerPrx
    _server_id: str

    def __init__(self, server: MumbleServer.ServerPrx, server_id: str):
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


class MumbleClient:
    """
    Communicator to a Mumble servers using Ice.
    """
    meta: MumbleServer.MetaPrx = None
    servers: list[MumbleServer.ServerPrx]
    comm: Ice.Communicator = None

    def __init__(self, host: str = 'localhost', port: int = 6502, secret: str = None):
        self.host = host
        self.port = port
        self.proxy = f'Meta:tcp -h {self.host} -p {self.port}'
        self.secret = secret
        self.servers = []
        # connect() can be called from request handlers and the heartbeat thread.
        self._lock = threading.RLock()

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

                idd = Ice.InitializationData()
                idd.properties = props

                self.comm = Ice.initialize(idd)
                if self.secret:
                    self.comm.getImplicitContext().put('secret', self.secret)

                base = self.comm.stringToProxy(self.proxy)
                meta = MumbleServer.MetaPrx.checkedCast(base)
                assert meta is not None

                self.servers = list(meta.getAllServers())
                print(f"Found {len(self.servers)} servers")

                self.bind_events(meta)
                self.meta = meta
                return self.meta

            except MumbleServer.InvalidSecretException as e:
                print(f"Invalid secret: {e}")
            except Exception as e:
                print(f"Error connecting to Mumble server: {e}")

            self.disconnect()
            return None

    def disconnect(self):
        with self._lock:
            if self.comm is not None:
                try:
                    self.comm.destroy()
                except Exception as e:
                    print(f"Error closing Ice communicator: {e}")

            self.comm = None
            self.meta = None
            self.servers = []

    def is_connected(self) -> bool:
        return self.meta is not None

    def refresh_servers(self):
        """Re-read the server list. Also acts as a liveness check on Meta."""
        with self._lock:
            if self.meta is None:
                raise ConnectionError('Not connected to Mumble')
            self.servers = list(self.meta.getAllServers())

    def track_server(self, server: MumbleServer.ServerPrx):
        """Add a server to `servers` if it isn't already listed."""
        with self._lock:
            identity = server.ice_getIdentity()
            if not any(s.ice_getIdentity() == identity for s in self.servers):
                # Replace rather than append so readers iterating the old
                # list on another thread aren't affected.
                self.servers = self.servers + [server]

    def attach_server_callback(self, adapter, server: MumbleServer.ServerPrx):
        server_cb = MumbleServer.ServerCallbackPrx.uncheckedCast(
            adapter.addWithUUID(ServerCallback(server, str(server.id())))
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
            self.attach_server_callback(adapter, server)


_client = None


def get_mumble_client():
    global _client
    if _client is None:
        if os.environ.get('ICE_HOST') is None:
            raise KeyError('Missing required ICE_HOST envvar')

        _client = MumbleClient(
            host=os.environ.get('ICE_HOST'),
            port=os.environ.get('ICE_PORT') or 6502,
            secret=os.environ.get('ICE_SECRET')
        )
        if _client.connect():
            print(f"Connected to Mumble server at {_client.host}:{_client.port}")
        else:
            # Keep the client around; the heartbeat keeps retrying.
            print(f"Could not connect to Mumble server at {_client.host}:{_client.port}")

    return _client


def get_mumble_servers() -> list[MumbleServer.ServerPrx]:
    client = get_mumble_client()
    return client.servers or []


def get_mumble_server(server_id: str) -> MumbleServer.ServerPrx | None:
    client = get_mumble_client()
    for server in client.servers:
        if str(server.id()) == server_id:
            return server

    return None


def get_mumble_meta() -> MumbleServer.MetaPrx:
    """The Meta proxy exposes server-wide info (version, uptime)."""
    meta = get_mumble_client().meta
    if meta is None:
        raise ConnectionError('Not connected to Mumble')
    return meta


def mumble_heartbeat():
    """Check and refresh the Mumble server connection.

    Pings Meta rather than individual servers so a dead connection is still
    noticed when there are no servers, and refreshes the server list so
    servers created or deleted since the last check show up.
    """
    client = get_mumble_client()
    if not client.is_connected():
        print("Heartbeat: Not connected, reconnecting...")
        client.connect()
        return

    try:
        client.refresh_servers()
    except Exception as e:
        print(f"Heartbeat: {e!r}, reconnecting...")
        client.connect()
