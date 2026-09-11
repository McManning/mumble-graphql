
import strawberry
from strawberry import ID
from mumble import get_mumble_servers, get_mumble_server, get_mumble_meta
from schema_types import Server, Version, UserNameId


@strawberry.type
class Query:
    @strawberry.field(description="Get a list of all servers.")
    def servers(self) -> list[Server]:
        return [Server(s) for s in get_mumble_servers()]

    @strawberry.field(description="Get the Mumble (Murmur) server software version.")
    def version(self) -> Version:
        major, minor, patch, text = get_mumble_meta().getVersion()
        return Version(major=major, minor=minor, patch=patch, text=text)

    @strawberry.field(description="Uptime of a single virtual server in seconds.")
    def server_uptime(self, server_id: ID) -> int:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")
        return server.getUptime()

    @strawberry.field(description="Resolve registered user IDs to names.")
    def user_names(self, server_id: ID, ids: list[ID]) -> list[UserNameId]:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")
        # getUserNames returns a dict {userid: name}.
        result = server.getUserNames([int(i) for i in ids])
        return [UserNameId(user_id=str(uid), name=name) for uid, name in result.items()]

    @strawberry.field(description="Resolve registered user names to IDs.")
    def user_ids(self, server_id: ID, names: list[str]) -> list[UserNameId]:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")
        # getUserIds returns a dict {name: userid}.
        result = server.getUserIds(list(names))
        return [UserNameId(user_id=str(uid), name=name) for name, uid in result.items()]

    @strawberry.field(description="Is a registered user listening to a channel (without being joined to it)?")
    def is_listening(self, server_id: ID, user_id: ID, channel_id: ID) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")
        return server.isListening(int(user_id), int(channel_id))

    @strawberry.field(description="Channels a registered user is listening to.")
    def listening_channels(self, server_id: ID, user_id: ID) -> list[ID]:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")
        return [str(c) for c in server.getListeningChannels(int(user_id))]

    @strawberry.field(description="Registered users listening to a channel.")
    def listening_users(self, server_id: ID, channel_id: ID) -> list[ID]:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")
        return [str(u) for u in server.getListeningUsers(int(channel_id))]
