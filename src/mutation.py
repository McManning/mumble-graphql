
import strawberry
from typing import Optional
from strawberry import ID
from ice_calls import call
from mumble import require_mumble_server

import MumbleServer
from events import text_message_events
from schema_types import Channel, Server, TextMessageEvent, User, UserStateInput


def _publish_server_message(server, server_id, text, sessions=(), channels=(), trees=()):
    """Publish a message the server sent to the `textMessage` subscription.

    Murmur only fires the userTextMessage callback for messages typed by
    connected clients, never for ones sent through Ice. So messages sent via
    this API are published here, with no sender. Messages other Ice clients
    send directly are invisible to us.
    """
    message = MumbleServer.TextMessage(
        sessions=list(sessions), channels=list(channels), trees=list(trees), text=text)
    text_message_events.publish(
        TextMessageEvent(None, message, server, str(server_id)))


@strawberry.type
class Mutation:
    @strawberry.mutation(description="Update the welcome message for a server. Returns the server.")
    async def update_welcome_message(self, server_id: ID, text: str) -> Server:
        server = require_mumble_server(server_id)
        await call(server.setConf, "welcometext", text)
        return Server(server, str(server_id))

    @strawberry.mutation(description="Send text message to a single user. Also published to the `textMessage` subscription with a null sender.")
    async def send_message(self, server_id: ID, session_id: ID, text: str) -> bool:
        server = require_mumble_server(server_id)
        await call(server.sendMessage, int(session_id), text)
        _publish_server_message(server, server_id, text, sessions=[int(session_id)])
        return True

    @strawberry.mutation(description="Send text message to channel or a tree of channels. Also published to the `textMessage` subscription with a null sender.")
    async def send_channel_message(self, server_id: ID, channel_id: ID, text: str, tree: bool = True) -> bool:
        server = require_mumble_server(server_id)
        await call(server.sendMessageChannel, int(channel_id), tree, text)
        if tree:
            _publish_server_message(server, server_id, text, trees=[int(channel_id)])
        else:
            _publish_server_message(server, server_id, text, channels=[int(channel_id)])
        return True

    @strawberry.mutation(description="Set user state. You can use this to move, mute and deafen users. Returns the updated user.")
    async def set_user_state(self, server_id: ID, input: UserStateInput) -> User:
        server = require_mumble_server(server_id)

        def update():
            # Read-modify-write in one worker hop.
            user = server.getState(int(input.id))
            if input.mute is not None:
                user.mute = input.mute

            if input.deaf is not None:
                user.deaf = input.deaf

            if input.suppress is not None:
                user.suppress = input.suppress

            if input.channel is not None:
                user.channel = int(input.channel)

            server.setState(user)
            # Re-read so the result reflects what Murmur actually applied.
            return server.getState(int(input.id))

        return User(await call(update), server, str(server_id))

    @strawberry.mutation(description="Update a channel's name and/or description. Only the fields you pass are changed. Returns the updated channel.")
    async def update_channel(
        self,
        server_id: ID,
        channel_id: ID,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Channel:
        server = require_mumble_server(server_id)

        def update():
            # Round-trip the full struct: setChannelState needs every field, so we
            # fetch current state and change only the fields that were provided.
            state = server.getChannelState(int(channel_id))
            if name is not None:
                state.name = name

            if description is not None:
                state.description = description

            server.setChannelState(state)
            return server.getChannelState(int(channel_id))

        return Channel(await call(update))

    @strawberry.mutation(description="Kick a connected user by session ID.")
    async def kick_user(self, server_id: ID, session_id: ID, reason: str = "") -> bool:
        server = require_mumble_server(server_id)
        await call(server.kickUser, int(session_id), reason)
        return True

    @strawberry.mutation(description="Create a channel under a parent. Returns the new channel.")
    async def add_channel(self, server_id: ID, name: str, parent_id: ID) -> Channel:
        server = require_mumble_server(server_id)

        def add():
            new_id = server.addChannel(name, int(parent_id))
            return server.getChannelState(new_id)

        return Channel(await call(add))

    @strawberry.mutation(description="Remove a channel by ID.")
    async def remove_channel(self, server_id: ID, channel_id: ID) -> bool:
        server = require_mumble_server(server_id)
        await call(server.removeChannel, int(channel_id))
        return True

    @strawberry.mutation(description="Re-send the server welcome message to specific registered user IDs.")
    async def send_welcome_message(self, server_id: ID, user_ids: list[ID]) -> bool:
        server = require_mumble_server(server_id)
        await call(server.sendWelcomeMessage, [int(i) for i in user_ids])
        return True

    @strawberry.mutation(description="Make a registered user start listening to a channel without joining it.")
    async def start_listening(self, server_id: ID, user_id: ID, channel_id: ID) -> bool:
        server = require_mumble_server(server_id)
        await call(server.startListening, int(user_id), int(channel_id))
        return True

    @strawberry.mutation(description="Make a registered user stop listening to a channel.")
    async def stop_listening(self, server_id: ID, user_id: ID, channel_id: ID) -> bool:
        server = require_mumble_server(server_id)
        await call(server.stopListening, int(user_id), int(channel_id))
        return True
