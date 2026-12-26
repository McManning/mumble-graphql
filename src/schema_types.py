from datetime import datetime, timezone
from enum import Enum
from typing import Optional
import strawberry

import MumbleServer
from ice_calls import call, call_or_none
from textures import get_texture
from utils import address_tuple_to_ipv6, format_client_version


@strawberry.type
class Server:
    _server: strawberry.Private[MumbleServer.ServerPrx]
    _server_id: strawberry.Private[str]

    def __init__(self, server: MumbleServer.ServerPrx, server_id: str):
        self._server = server
        self._server_id = server_id

    @strawberry.field(description="Get the ID of the server.")
    def id(self) -> strawberry.ID:
        return self._server_id

    @strawberry.field(description="Check if the server is running.")
    async def is_running(self) -> bool:
        return await call(self._server.isRunning)

    @strawberry.field(description="Get the channels for this server. This includes all nested channels as a flat list.")
    async def channels(self) -> list["Channel"]:
        channels = await call(self._server.getChannels)
        return [Channel(c) for c in channels.values()]

    @strawberry.field(description="Get all currently connected users on the server.")
    async def users(self) -> list["User"]:
        users = await call(self._server.getUsers)
        return [User(u, self._server, self._server_id) for u in users.values()]

    @strawberry.field(description="Get the welcome message for the server. Falls back to the default from the Murmur config file when the server has no override.")
    async def welcome_message(self) -> str:
        # getConf returns "" when this server doesn't override the key; Murmur
        # then uses the value from its ini file, exposed via getDefaultConf.
        text = await call(self._server.getConf, "welcometext")
        if text:
            return text

        from mumble import get_mumble_meta  # mumble imports this module
        defaults = await call(get_mumble_meta().getDefaultConf)
        return defaults.get("welcometext", "")


@strawberry.type
class Channel:
    _channel: strawberry.Private[MumbleServer.Channel]

    def __init__(self, channel: MumbleServer.Channel):
        self._channel = channel

    @strawberry.field(description="Get the ID of the channel.")
    def id(self) -> strawberry.ID:
        return self._channel.id

    @strawberry.field(description="Get the name of the channel.")
    def name(self) -> str:
        return self._channel.name

    @strawberry.field(description="Get the ID of the parent channel. Null for the root channel.")
    def parent(self) -> Optional[strawberry.ID]:
        # Murmur reports the root channel's parent as -1.
        if self._channel.parent < 0:
            return None
        return self._channel.parent

    @strawberry.field(description="List of linked channel IDs")
    def links(self) -> list[strawberry.ID]:
        return list(self._channel.links)

    @strawberry.field(description="Get the description of the channel.")
    def description(self) -> str:
        return self._channel.description

    @strawberry.field(description="Check if the channel is temporary.")
    def temporary(self) -> bool:
        return self._channel.temporary

    @strawberry.field(description="Position of the channel which is used in Client for sorting.")
    def position(self) -> int:
        return self._channel.position


@strawberry.input
class UserStateInput:
    id: strawberry.ID
    channel: Optional[strawberry.ID] = None
    mute: Optional[bool] = None
    deaf: Optional[bool] = None
    suppress: Optional[bool] = None


@strawberry.type(description="Mumble server version.")
class Version:
    major: int
    minor: int
    patch: int
    text: str


@strawberry.type(description="A registered user id paired with their name.")
class UserNameId:
    user_id: strawberry.ID
    name: str


@strawberry.type
class User:
    _user: strawberry.Private[MumbleServer.User]
    _server: strawberry.Private[MumbleServer.ServerPrx]
    _server_id: strawberry.Private[str]

    def __init__(self, user: MumbleServer.User, server: MumbleServer.ServerPrx, server_id: str):
        self._user = user
        self._server = server
        self._server_id = server_id

    @strawberry.field(description="Session ID. This identifies the connection to the server.")
    def id(self) -> strawberry.ID:
        return self._user.session

    @strawberry.field(description="Registered User ID. -1 if the user is anonymous.")
    def user_id(self) -> strawberry.ID:
        return self._user.userid

    @strawberry.field(description="The name of the user.")
    def name(self) -> str:
        return self._user.name

    @strawberry.field(description="User comment. Shown as tooltip for this user.")
    def comment(self) -> str:
        return self._user.comment

    @strawberry.field(description="Channel ID the user is in. Matches `Channel.id`.")
    def channel(self) -> strawberry.ID:
        return self._user.channel

    @strawberry.field(description="Is user muted by the server?")
    def mute(self) -> bool:
        return self._user.mute

    @strawberry.field(description="Is the user self-muted?")
    def self_mute(self) -> bool:
        return self._user.selfMute

    @strawberry.field(description="Is user deafened by the server? If true, this implies mute.")
    def deaf(self) -> bool:
        return self._user.deaf

    @strawberry.field(description="Is the user self-deafened? If true, this implies mute.")
    def self_deaf(self) -> bool:
        return self._user.selfDeaf

    @strawberry.field(description="Is user suppressed by the server? If true, this implies mute.")
    def suppress(self) -> bool:
        return self._user.suppress

    @strawberry.field(description="Is the User recording?")
    def recording(self) -> bool:
        return self._user.recording

    @strawberry.field(description="Seconds user has been online.")
    def online_secs(self) -> int:
        return self._user.onlinesecs

    @strawberry.field(description="Idle time. This is how many seconds it is since the user last spoke. Other activity is not counted.")
    def idle_secs(self) -> int:
        return self._user.idlesecs

    @strawberry.field(description="Average transmission rate in bytes per second over the last few seconds.")
    def bytes_per_sec(self) -> int:
        return self._user.bytespersec

    @strawberry.field(description="Client OS.")
    def os(self) -> str:
        return self._user.os

    @strawberry.field(description="Client OS Version.")
    def os_version(self) -> str:
        return self._user.osversion

    @strawberry.field(description="Client version, formatted as `major.minor.patch`. Empty if unknown.")
    def version(self) -> str:
        return format_client_version(self._user.version, self._user.version2)

    @strawberry.field(description="Client release. For official releases, this equals the version. For snapshots and git compiles, this will be something else.")
    def release(self) -> str:
        return self._user.release

    @strawberry.field(description="Client address.")
    def address(self) -> str:
        return address_tuple_to_ipv6(self._user.address)

    @strawberry.field(description="Base64 encoded texture data URI. Only available for registered users.")
    async def texture(self) -> str | None:
        # ServerPrx.getTexture is only for registered users.
        if self._user.userid < 0:
            return None

        user_id = self._user.userid
        # The fetch and the PNG re-encode both block, so run the whole
        # cache lookup in a worker thread.
        return await call(
            get_texture,
            self._server_id,
            user_id,
            lambda: self._server.getTexture(user_id),
        )


@strawberry.type(description="Event when a user or the server sends a text message.")
class TextMessageEvent:
    _user: strawberry.Private[Optional[MumbleServer.User]]
    _message: strawberry.Private[MumbleServer.TextMessage]
    _server: strawberry.Private[MumbleServer.ServerPrx]
    _server_id: strawberry.Private[str]
    _timestamp: strawberry.Private[datetime]

    def __init__(self, user: Optional[MumbleServer.User], message: MumbleServer.TextMessage, server: MumbleServer.ServerPrx, server_id: str):
        """`user` is None for messages the server sent (via this API's mutations)."""
        self._user = user
        self._message = message
        self._server = server
        self._server_id = server_id
        self._timestamp = datetime.now(timezone.utc)

    @strawberry.field(description="The user who sent the message, including their session ID (`User.id`). Null if the server sent it through this API's `sendMessage` / `sendChannelMessage` mutations.")
    def user(self) -> Optional[User]:
        if self._user is None:
            return None
        return User(self._user, self._server, self._server_id)

    @strawberry.field(description="Registered user ID of the sender. -1 if the sender is anonymous; use `user.id` (session ID) to identify anonymous senders. Null if the server sent the message.")
    def user_id(self) -> Optional[strawberry.ID]:
        if self._user is None:
            return None
        return self._user.userid

    @strawberry.field(description="The contents of the message.")
    def text(self) -> str:
        return self._message.text

    @strawberry.field(description="The server this message was sent to.")
    def server_id(self) -> strawberry.ID:
        return self._server_id

    @strawberry.field(description="When this API received the event, in UTC.")
    def timestamp(self) -> datetime:
        return self._timestamp

    @strawberry.field(description="Channels who were sent this message. Matches `Channel.id`.")
    def channel_ids(self) -> list[strawberry.ID]:
        return list(self._message.channels or [])

    @strawberry.field(description="Channels whose whole tree (the channel and all its subchannels) was sent this message. Matches `Channel.id`.")
    def tree_ids(self) -> list[strawberry.ID]:
        return list(self._message.trees or [])

    @strawberry.field(description="Sessions (connected users) who were sent this message.")
    def session_ids(self) -> list[strawberry.ID]:
        return list(self._message.sessions or [])


@strawberry.enum
class UserChangeType(Enum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    STATE_CHANGED = "state_changed"


@strawberry.type(description="Event when a user changes their state.")
class UserChangeEvent:
    changeType: UserChangeType

    _server: strawberry.Private[MumbleServer.ServerPrx]
    _user: strawberry.Private[MumbleServer.User]

    _server_id: strawberry.Private[str]
    _timestamp: strawberry.Private[datetime]

    def __init__(self, changeType: UserChangeType, user: MumbleServer.User, server: MumbleServer.ServerPrx, server_id: str):
        self.changeType = changeType
        self._user = user
        self._server = server
        self._server_id = server_id
        self._timestamp = datetime.now(timezone.utc)

    @strawberry.field(description="The user who changed their state.")
    def user(self) -> User:
        return User(self._user, self._server, self._server_id)

    @strawberry.field(description="The server this user is connected to.")
    def server_id(self) -> strawberry.ID:
        return self._server_id

    @strawberry.field(description="When this API received the event, in UTC.")
    def timestamp(self) -> datetime:
        return self._timestamp


@strawberry.enum
class ChannelChangeType(Enum):
    CREATED = "created"
    REMOVED = "removed"
    STATE_CHANGED = "state_changed"


@strawberry.type(description="Event when a channel changes its state.")
class ChannelChangeEvent:
    changeType: ChannelChangeType

    _channel: strawberry.Private[MumbleServer.Channel]
    _server: strawberry.Private[MumbleServer.ServerPrx]

    _server_id: strawberry.Private[str]
    _timestamp: strawberry.Private[datetime]

    def __init__(self, changeType: ChannelChangeType, channel: MumbleServer.Channel, server: MumbleServer.ServerPrx, server_id: str):
        self.changeType = changeType
        self._channel = channel
        self._server = server
        self._server_id = server_id
        self._timestamp = datetime.now(timezone.utc)

    @strawberry.field(description="The channel that changed its state.")
    def channel(self) -> Channel:
        return Channel(self._channel)

    @strawberry.field(description="The parent server for this channel.")
    def server_id(self) -> strawberry.ID:
        return self._server_id

    @strawberry.field(description="When this API received the event, in UTC.")
    def timestamp(self) -> datetime:
        return self._timestamp


@strawberry.enum(description="Which Mumble client menu shows a context action.")
class ContextActionContext(Enum):
    SERVER = strawberry.enum_value(0x01, description="The Server menu in the client's main menu bar.")
    CHANNEL = strawberry.enum_value(0x02, description="A channel's right-click menu.")
    USER = strawberry.enum_value(0x04, description="A user's right-click menu.")


@strawberry.type(description="Event when a user clicks a context action menu entry added by the `contextAction` subscription.")
class ContextActionEvent:
    _registration_id: strawberry.Private[str]
    _action: strawberry.Private[str]
    _user: strawberry.Private[MumbleServer.User]
    _session: strawberry.Private[int]
    _channel_id: strawberry.Private[int]
    _server: strawberry.Private[MumbleServer.ServerPrx]
    _server_id: strawberry.Private[str]
    _timestamp: strawberry.Private[datetime]

    def __init__(self, registration, user: MumbleServer.User, session: int, channel_id: int, server: MumbleServer.ServerPrx, server_id: str):
        """`registration` is a context_actions.ContextActionRegistration."""
        self._registration_id = registration.id
        self._action = registration.action
        self._user = user
        self._session = session
        self._channel_id = channel_id
        self._server = server
        self._server_id = server_id
        self._timestamp = datetime.now(timezone.utc)

    @strawberry.field(description="The `action` given to the subscription.")
    def action(self) -> str:
        return self._action

    @strawberry.field(description="The user who clicked the menu entry.")
    def user(self) -> User:
        return User(self._user, self._server, self._server_id)

    @strawberry.field(description="Session ID (`User.id`) of the user whose menu was used. Null unless clicked in a USER context menu.")
    def target_session_id(self) -> Optional[strawberry.ID]:
        # Murmur sends 0 when there is no target user.
        return self._session if self._session > 0 else None

    @strawberry.field(description="The user whose menu was used, as they are now. Null unless clicked in a USER context menu, or if they have since disconnected.")
    async def target_user(self) -> Optional[User]:
        if self._session <= 0:
            return None
        user = await call_or_none(
            (MumbleServer.InvalidSessionException, MumbleServer.ServerBootedException),
            self._server.getState, self._session)
        return None if user is None else User(user, self._server, self._server_id)

    @strawberry.field(description="ID of the channel whose menu was used. Null unless clicked in a CHANNEL context menu.")
    def target_channel_id(self) -> Optional[strawberry.ID]:
        # Murmur sends -1 when there is no target channel.
        return self._channel_id if self._channel_id >= 0 else None

    @strawberry.field(description="The channel whose menu was used, as it is now. Null unless clicked in a CHANNEL context menu, or if it has since been removed.")
    async def target_channel(self) -> Optional[Channel]:
        if self._channel_id < 0:
            return None
        channel = await call_or_none(
            (MumbleServer.InvalidChannelException, MumbleServer.ServerBootedException),
            self._server.getChannelState, self._channel_id)
        return None if channel is None else Channel(channel)

    @strawberry.field(description="The server the action was clicked on.")
    def server_id(self) -> strawberry.ID:
        return self._server_id

    @strawberry.field(description="When this API received the click, in UTC.")
    def timestamp(self) -> datetime:
        return self._timestamp
