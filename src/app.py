# autopep8: off
import logging
import sys
from pathlib import Path
from contextlib import asynccontextmanager
from apscheduler.schedulers.background import BackgroundScheduler

parent_dir = Path(__file__).resolve().parent
if str(parent_dir) not in sys.path:
    sys.path.insert(0, str(parent_dir))


import asyncio
import os
import strawberry
from fastapi import FastAPI

from strawberry.fastapi import GraphQLRouter

# Configure before importing app modules so their loggers inherit it.
# LOG_LEVEL=DEBUG also logs every published event.
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("app")

from auth import BasicAuthMiddleware, get_basic_auth_credentials
from mumble import get_mumble_client, mumble_heartbeat
from query import Query
from mutation import Mutation
from subscription import Subscription

schema = strawberry.Schema(
    query=Query,
    mutation=Mutation,
    subscription=Subscription
)

graphql_app = GraphQLRouter(schema)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Connect up front (in a worker thread, since it blocks) rather than on
    # the first request. Fails fast if ICE_HOST is missing; if Mumble is just
    # unreachable, startup continues and the heartbeat keeps retrying.
    client = await asyncio.to_thread(get_mumble_client)

    scheduler = BackgroundScheduler()
    scheduler.add_job(mumble_heartbeat, "interval", seconds = 30)
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)
        await asyncio.to_thread(client.disconnect)
        client.context_actions.shutdown()

app = FastAPI(lifespan=lifespan)


# Optional HTTP Basic auth: enabled only when both env vars are set.
_basic_auth = get_basic_auth_credentials()
if _basic_auth:
    app.add_middleware(BasicAuthMiddleware, user=_basic_auth[0], password=_basic_auth[1])
    log.info("GraphQL basic auth: ENABLED")
else:
    log.info("GraphQL basic auth: disabled (set GRAPHQL_BASIC_AUTH_USER and GRAPHQL_BASIC_AUTH_PASSWORD to enable)")

app.include_router(graphql_app, prefix="/graphql")
