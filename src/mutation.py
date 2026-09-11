
import strawberry
from typing import Optional
from strawberry import ID
from mumble import get_mumble_server

from schema_types import *


@strawberry.type
class Mutation:
    @strawberry.mutation(description="Update the welcome message for a server.")
    def update_welcome_message(self, server_id: ID, text: str) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.setConf("welcometext", text)
        return True

    @strawberry.mutation(description="Send text message to a single user.")
    def send_message(self, server_id: ID, session_id: ID, text: str) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.sendMessage(int(session_id), text)
        return True

    @strawberry.mutation(description="Send text message to channel or a tree of channels.")
    def send_channel_message(self, server_id: ID, channel_id: ID, text: str,  tree: bool = True) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.sendMessageChannel(int(channel_id), tree, text)
        return True

    @strawberry.mutation(description="Set user state. You can use this to move, mute and deafen users.")
    def user_state(self, server_id: ID, input: UserStateInput) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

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
        return True

    @strawberry.mutation(description="Update a channel's name and/or description. Only the fields you pass are changed.")
    def update_channel(
        self,
        server_id: ID,
        channel_id: ID,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        # Round-trip the full struct: setChannelState needs every field, so we
        # fetch current state and change only the fields that were provided.
        state = server.getChannelState(int(channel_id))
        if name is not None:
            state.name = name

        if description is not None:
            state.description = description

        server.setChannelState(state)
        return True

    @strawberry.mutation(description="Kick a connected user by session ID.")
    def kick_user(self, server_id: ID, session_id: ID, reason: str = "") -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.kickUser(int(session_id), reason)
        return True

    @strawberry.mutation(description="Create a channel under a parent. Returns the new channel's ID.")
    def add_channel(self, server_id: ID, name: str, parent_id: ID) -> ID:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        new_id = server.addChannel(name, int(parent_id))
        return str(new_id)

    @strawberry.mutation(description="Remove a channel by ID.")
    def remove_channel(self, server_id: ID, channel_id: ID) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.removeChannel(int(channel_id))
        return True

    @strawberry.mutation(description="Re-send the server welcome message to specific registered user IDs.")
    def send_welcome_message(self, server_id: ID, user_ids: list[ID]) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.sendWelcomeMessage([int(i) for i in user_ids])
        return True

    @strawberry.mutation(description="Make a registered user start listening to a channel without joining it.")
    def start_listening(self, server_id: ID, user_id: ID, channel_id: ID) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.startListening(int(user_id), int(channel_id))
        return True

    @strawberry.mutation(description="Make a registered user stop listening to a channel.")
    def stop_listening(self, server_id: ID, user_id: ID, channel_id: ID) -> bool:
        server = get_mumble_server(server_id)
        if not server:
            raise ValueError(f"Server with ID {server_id} not found")

        server.stopListening(int(user_id), int(channel_id))
        return True
