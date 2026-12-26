
import asyncio
import typing
from typing import Annotated, Callable, Optional

import strawberry
from strawberry import ID

from context_actions import ContextActionRegistration, ContextActionRegistry, UserFilter
from events import EventManager, text_message_events, user_change_events, channel_change_events, context_action_events
from ice_calls import error
from mumble import get_mumble_client, require_mumble_server
from schema_types import ChannelChangeEvent, ContextActionContext, ContextActionEvent, TextMessageEvent, UserChangeEvent


async def create_subscription(manager: EventManager, matches: Optional[Callable[[typing.Any], bool]] = None):
    subscription_id = manager.add_subscriber()
    try:
        while True:
            events = await manager.next_events(subscription_id)
            if matches is not None:
                events = [e for e in events if matches(e)]
            # Don't send empty batches when everything was filtered out.
            if events:
                yield events
    finally:
        # Runs on client disconnect (cancellation / generator close) and errors.
        manager.remove_subscriber(subscription_id)


async def _context_action_stream(registry: ContextActionRegistry, registration: ContextActionRegistration):
    try:
        await asyncio.wrap_future(registry.register(registration))
        async for events in create_subscription(
                context_action_events, lambda e: e._registration_id == registration.id):
            yield events
    finally:
        # Removes the menu entry once the GraphQL client goes away.
        # Not awaited: this can run during cancellation.
        registry.unregister(registration.id)


def _parse_user_ids(user_ids: Optional[list[ID]]) -> Optional[list[int]]:
    if user_ids is None:
        return None
    try:
        return [int(u) for u in user_ids]
    except ValueError:
        raise error("userIds must be numeric registered user IDs.", "BAD_REQUEST")


def _same_id(a, b) -> bool:
    # IDs arrive as strings from GraphQL but are ints in Ice structs.
    return str(a) == str(b)


def _matches_server(event, server_id: Optional[ID]) -> bool:
    return server_id is None or _same_id(event._server_id, server_id)


@strawberry.type
class Subscription:
    @strawberry.subscription(description="Text messages sent by users, or by the server through this API. All arguments are optional filters; omit them to receive every message.")
    async def text_message(
        self,
        server_id: Annotated[Optional[ID], strawberry.argument(description="Only messages on this server.")] = None,
        channel_id: Annotated[Optional[ID], strawberry.argument(description="Only messages addressed to this channel, either directly or as the root of a channel tree. A message sent to a parent channel's tree does not match its subchannels.")] = None,
    ) -> typing.AsyncGenerator[list[TextMessageEvent], None]:
        def matches(e: TextMessageEvent) -> bool:
            if not _matches_server(e, server_id):
                return False
            if channel_id is not None:
                targets = list(e._message.channels or []) + list(e._message.trees or [])
                return any(_same_id(c, channel_id) for c in targets)
            return True

        return create_subscription(text_message_events, matches)

    @strawberry.subscription(description="Users connecting, disconnecting or changing state. All arguments are optional filters; omit them to receive every change.")
    async def user_change(
        self,
        server_id: Annotated[Optional[ID], strawberry.argument(description="Only changes on this server.")] = None,
        session_id: Annotated[Optional[ID], strawberry.argument(description="Only changes for this user session (`User.id`).")] = None,
    ) -> typing.AsyncGenerator[list[UserChangeEvent], None]:
        def matches(e: UserChangeEvent) -> bool:
            return _matches_server(e, server_id) and (
                session_id is None or _same_id(e._user.session, session_id))

        return create_subscription(user_change_events, matches)

    @strawberry.subscription(description="Channels being created, removed or changed. All arguments are optional filters; omit them to receive every change.")
    async def channel_change(
        self,
        server_id: Annotated[Optional[ID], strawberry.argument(description="Only changes on this server.")] = None,
        channel_id: Annotated[Optional[ID], strawberry.argument(description="Only changes to this channel.")] = None,
    ) -> typing.AsyncGenerator[list[ChannelChangeEvent], None]:
        def matches(e: ChannelChangeEvent) -> bool:
            return _matches_server(e, server_id) and (
                channel_id is None or _same_id(e._channel.id, channel_id))

        return create_subscription(channel_change_events, matches)

    @strawberry.subscription(description="Add an entry to Mumble clients' menus and receive an event each time someone clicks it. The entry exists only while this subscription is open. Restrict who sees it with `userIds`, `usernames` and `groups`; a user sees it if they match any one given. With none given, every user sees it. Mumble does not check permissions for these entries, so verify `user` before acting on sensitive actions.")
    async def context_action(
        self,
        server_id: Annotated[ID, strawberry.argument(description="Server to add the menu entry on.")],
        action: Annotated[str, strawberry.argument(description="Name for this action, reported back as `ContextActionEvent.action`. Not shown to users.")],
        text: Annotated[str, strawberry.argument(description="Menu label shown in the Mumble client.")],
        contexts: Annotated[list[ContextActionContext], strawberry.argument(description="Which menus show the entry: SERVER is the Server menu in the client's main menu bar; CHANNEL and USER are a channel's or user's right-click menu.")],
        user_ids: Annotated[Optional[list[ID]], strawberry.argument(description="Show the entry to these registered users (`User.userId`).")] = None,
        usernames: Annotated[Optional[list[str]], strawberry.argument(description="Show the entry to users with these names (case-insensitive). Unregistered users can pick any unregistered name, so prefer `userIds` or `groups` for anything sensitive.")] = None,
        groups: Annotated[Optional[list[str]], strawberry.argument(description="Show the entry to registered members of these groups, as defined in the root channel's ACL. Membership is checked when a user connects (or when this subscription starts), so later group changes apply from the user's next connection.")] = None,
    ) -> typing.AsyncGenerator[list[ContextActionEvent], None]:
        if not action.strip():
            raise error("action must not be empty.", "BAD_REQUEST")
        if not text.strip():
            raise error("text must not be empty.", "BAD_REQUEST")
        if not contexts:
            raise error("contexts must include at least one context.", "BAD_REQUEST")

        require_mumble_server(server_id)

        context_mask = 0
        for c in contexts:
            context_mask |= c.value

        registration = ContextActionRegistration(
            server_id=str(server_id),
            action=action,
            text=text,
            contexts=context_mask,
            user_filter=UserFilter.create(_parse_user_ids(user_ids), usernames, groups),
        )
        return _context_action_stream(get_mumble_client().context_actions, registration)
