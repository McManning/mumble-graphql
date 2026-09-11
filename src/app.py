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
import strawberry
from fastapi import FastAPI

from strawberry.fastapi import GraphQLRouter

from auth import BasicAuthMiddleware, get_basic_auth_credentials
from mumble import mumble_heartbeat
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
    scheduler = BackgroundScheduler()
    scheduler.add_job(mumble_heartbeat, "interval", seconds = 30)
    scheduler.start()
    yield

app = FastAPI(lifespan=lifespan)


# Optional HTTP Basic auth: enabled only when both env vars are set.
_basic_auth = get_basic_auth_credentials()
if _basic_auth:
    app.add_middleware(BasicAuthMiddleware, user=_basic_auth[0], password=_basic_auth[1])
    print("GraphQL basic auth: ENABLED")
else:
    print("GraphQL basic auth: disabled (set GRAPHQL_BASIC_AUTH_USER and GRAPHQL_BASIC_AUTH_PASSWORD to enable)")

app.include_router(graphql_app, prefix="/graphql")
