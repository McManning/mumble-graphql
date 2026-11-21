
import typing
import strawberry

from events import EventManager, text_message_events, user_change_events, channel_change_events
from schema_types import ChannelChangeEvent, TextMessageEvent, UserChangeEvent


async def create_subscription(manager: EventManager):
    subscription_id = manager.add_subscriber()
    try:
        while True:
            yield await manager.next_events(subscription_id)
    finally:
        # Runs on client disconnect (cancellation / generator close) and errors.
        manager.remove_subscriber(subscription_id)


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def text_message(self) -> typing.AsyncGenerator[list[TextMessageEvent], None]:
        return create_subscription(text_message_events)

    @strawberry.subscription
    async def user_change(self) -> typing.AsyncGenerator[list[UserChangeEvent], None]:
        return create_subscription(user_change_events)

    @strawberry.subscription
    async def channel_change(self) -> typing.AsyncGenerator[list[ChannelChangeEvent], None]:
        return create_subscription(channel_change_events)
