
from typing import Optional

import strawberry
from strawberry import ID
import MumbleServer
from ice_calls import call, call_or_none
from mumble import find_mumble_server, get_mumble_servers, get_mumble_meta, require_mumble_server
from schema_types import Channel, Server, User, Version, UserNameId


@strawberry.type
class Query:
    @strawberry.field(description="Get a list of all servers.")
    def servers(self) -> list[Server]:
        return [Server(s, sid) for sid, s in get_mumble_servers().items()]

    @strawberry.field(description="Get a single server by ID. Null if no such server exists.")
    def server(self, id: ID) -> Optional[Server]:
        server = find_mumble_server(id)
        return Server(server, str(id)) if server else None

    @strawberry.field(description="Get a single channel by ID. Null if no such channel exists.")
    async def channel(self, server_id: ID, id: ID) -> Optional[Channel]:
        server = require_mumble_server(server_id)
        state = await call_or_none(
            (MumbleServer.InvalidChannelException,), server.getChannelState, int(id))
        return Channel(state) if state else None

    @strawberry.field(description="Get a single connected user by session ID. Null if no such session exists.")
    async def user(self, server_id: ID, session_id: ID) -> Optional[User]:
        server = require_mumble_server(server_id)
        state = await call_or_none(
            (MumbleServer.InvalidSessionException,), server.getState, int(session_id))
        return User(state, server, str(server_id)) if state else None

    @strawberry.field(description="Get the Mumble (Murmur) server software version.")
    async def version(self) -> Version:
        major, minor, patch, text = await call(get_mumble_meta().getVersion)
        return Version(major=major, minor=minor, patch=patch, text=text)

    @strawberry.field(description="Uptime of a single virtual server in seconds.")
    async def server_uptime(self, server_id: ID) -> int:
        server = require_mumble_server(server_id)
        return await call(server.getUptime)

    @strawberry.field(description="Resolve registered user IDs to names.")
    async def user_names(self, server_id: ID, ids: list[ID]) -> list[UserNameId]:
        server = require_mumble_server(server_id)
        # getUserNames returns a dict {userid: name}.
        result = await call(server.getUserNames, [int(i) for i in ids])
        return [UserNameId(user_id=str(uid), name=name) for uid, name in result.items()]

    @strawberry.field(description="Resolve registered user names to IDs.")
    async def user_ids(self, server_id: ID, names: list[str]) -> list[UserNameId]:
        server = require_mumble_server(server_id)
        # getUserIds returns a dict {name: userid}.
        result = await call(server.getUserIds, list(names))
        return [UserNameId(user_id=str(uid), name=name) for name, uid in result.items()]

    @strawberry.field(description="Is a registered user listening to a channel (without being joined to it)?")
    async def is_listening(self, server_id: ID, user_id: ID, channel_id: ID) -> bool:
        server = require_mumble_server(server_id)
        return await call(server.isListening, int(user_id), int(channel_id))

    @strawberry.field(description="Channels a registered user is listening to.")
    async def listening_channels(self, server_id: ID, user_id: ID) -> list[ID]:
        server = require_mumble_server(server_id)
        channels = await call(server.getListeningChannels, int(user_id))
        return [str(c) for c in channels]

    @strawberry.field(description="Registered users listening to a channel.")
    async def listening_users(self, server_id: ID, channel_id: ID) -> list[ID]:
        server = require_mumble_server(server_id)
        users = await call(server.getListeningUsers, int(channel_id))
        return [str(u) for u in users]
