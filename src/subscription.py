
import typing
from typing import Annotated, Callable, Optional

import strawberry
from strawberry import ID

from events import EventManager, text_message_events, user_change_events, channel_change_events
from schema_types import ChannelChangeEvent, TextMessageEvent, UserChangeEvent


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
