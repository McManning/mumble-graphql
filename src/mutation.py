
import strawberry
from typing import Optional
from strawberry import ID
from ice_calls import call
from mumble import require_mumble_server

from schema_types import UserStateInput


@strawberry.type
class Mutation:
    @strawberry.mutation(description="Update the welcome message for a server.")
    async def update_welcome_message(self, server_id: ID, text: str) -> bool:
        server = require_mumble_server(server_id)
        await call(server.setConf, "welcometext", text)
        return True

    @strawberry.mutation(description="Send text message to a single user.")
    async def send_message(self, server_id: ID, session_id: ID, text: str) -> bool:
        server = require_mumble_server(server_id)
        await call(server.sendMessage, int(session_id), text)
        return True

    @strawberry.mutation(description="Send text message to channel or a tree of channels.")
    async def send_channel_message(self, server_id: ID, channel_id: ID, text: str, tree: bool = True) -> bool:
        server = require_mumble_server(server_id)
        await call(server.sendMessageChannel, int(channel_id), tree, text)
        return True

    @strawberry.mutation(description="Set user state. You can use this to move, mute and deafen users.")
    async def user_state(self, server_id: ID, input: UserStateInput) -> bool:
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

        await call(update)
        return True

    @strawberry.mutation(description="Update a channel's name and/or description. Only the fields you pass are changed.")
    async def update_channel(
        self,
        server_id: ID,
        channel_id: ID,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> bool:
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

        await call(update)
        return True

    @strawberry.mutation(description="Kick a connected user by session ID.")
    async def kick_user(self, server_id: ID, session_id: ID, reason: str = "") -> bool:
        server = require_mumble_server(server_id)
        await call(server.kickUser, int(session_id), reason)
        return True

    @strawberry.mutation(description="Create a channel under a parent. Returns the new channel's ID.")
    async def add_channel(self, server_id: ID, name: str, parent_id: ID) -> ID:
        server = require_mumble_server(server_id)
        new_id = await call(server.addChannel, name, int(parent_id))
        return str(new_id)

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
