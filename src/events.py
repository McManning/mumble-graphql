
import asyncio
import logging
import threading
from typing import Generic, TypeVar
from uuid import UUID, uuid4

from schema_types import ChannelChangeEvent, ContextActionEvent, TextMessageEvent, UserChangeEvent

log = logging.getLogger(__name__)

TEvent = TypeVar("TEvent")


class EventManager(Generic[TEvent]):
    """Simple pub/sub for event subscriptions.

    Events are published from Ice callback threads but consumed by
    subscriptions on the asyncio event loop. Each subscriber gets its own
    asyncio.Queue, and publishers hand events to it through
    `loop.call_soon_threadsafe`, so nothing touches a queue off its loop.
    """

    def __init__(self):
        self._subscribers: dict[UUID, tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = {}
        self._lock = threading.Lock()

    def add_subscriber(self) -> UUID:
        """Register a subscriber. Must be called from the event loop that will consume it."""
        subscription_id = uuid4()
        loop = asyncio.get_running_loop()

        log.info('Add subscription id %s', subscription_id)
        with self._lock:
            self._subscribers[subscription_id] = (loop, asyncio.Queue())
        return subscription_id

    def remove_subscriber(self, subscription_id: UUID):
        with self._lock:
            removed = self._subscribers.pop(subscription_id, None)

        if removed is not None:
            log.info('Remove subscription id %s', subscription_id)

    async def next_events(self, subscription_id: UUID) -> list[TEvent]:
        """Wait for at least one event, then return it plus any others already queued."""
        with self._lock:
            entry = self._subscribers.get(subscription_id)

        if entry is None:
            raise ValueError(
                f"Subscription ID {subscription_id} no longer valid")

        _, queue = entry
        events = [await queue.get()]
        while True:
            try:
                events.append(queue.get_nowait())
            except asyncio.QueueEmpty:
                return events

    def publish(self, event: TEvent):
        log.debug('Publish event %s', event)

        with self._lock:
            subscribers = list(self._subscribers.values())

        for loop, queue in subscribers:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:
                # The subscriber's loop has closed (e.g. app shutdown).
                pass


text_message_events = EventManager[TextMessageEvent]()
user_change_events = EventManager[UserChangeEvent]()
channel_change_events = EventManager[ChannelChangeEvent]()
context_action_events = EventManager[ContextActionEvent]()
