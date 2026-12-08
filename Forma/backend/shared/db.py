import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from . import messages
from psycopg_pool import AsyncConnectionPool

from .telemetry import propagation


def connection_pool(*, max_size=10):
    return AsyncConnectionPool(
        os.environ["DATABASE_URL"],
        kwargs={"row_factory": dict_row, "connect_timeout": 5},
        min_size=1,
        max_size=max_size,
        timeout=5,
        open=False,
    )


@asynccontextmanager
async def connect(*, autocommit=False):
    async with await AsyncConnection.connect(
        os.environ["DATABASE_URL"],
        row_factory=dict_row,
        connect_timeout=5,
        autocommit=autocommit,
    ) as db:
        yield db


async def fetch_one(db, query, params=None):
    async with db.cursor() as cursor:
        await cursor.execute(query, params)
        return await cursor.fetchone()


async def fetch_all(db, query, params=None):
    async with db.cursor() as cursor:
        await cursor.execute(query, params)
        return await cursor.fetchall()


def now():
    return datetime.now(UTC)


class Outbox:
    def __init__(self, db):
        self.db = db

    async def emit(self, target: str, kind: str, operation: str, data: dict) -> None:
        envelope = {
            "messageId": str(uuid4()),
            "operationId": operation,
            "type": kind,
            "schemaVersion": 1,
            "objectId": str(data.get("order_id", data.get("user_id", operation))),
            "version": data.get("version", 1),
            "time": now().isoformat(),
            "data": data,
        }
        context = {}
        propagation.inject(context)
        if context:
            envelope["traceContext"] = context
        await messages.store(self.db, envelope)
        await self.db.execute(
            "INSERT INTO outbox(target,message_id) VALUES (%s,%s)", (target, envelope["messageId"])
        )


async def log_error(db, kind, operation, order_id, reason):
    await db.execute(
        "INSERT INTO exchange_errors(kind, operation, order_id, reason) VALUES (%s,%s,%s,%s)",
        (kind, str(operation), order_id, str(reason)[:400]),
    )
