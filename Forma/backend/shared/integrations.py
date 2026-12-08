"""Durable provider jobs. HTTP calls run outside database transactions."""

import json
from typing import Protocol

import httpx
from fastapi import APIRouter, Depends, Request
from psycopg import Error as DatabaseError
from .jobs import LEDGERS

from .contracts import Problem
from .db import Outbox, fetch_all, fetch_one, log_error
from .permissions import Permission
from .security import require, signature, verify


class Provider(Protocol):
    async def reconcile(self, job: dict) -> list[dict]: ...


class HttpProvider:
    def __init__(self, base: str, client: httpx.AsyncClient):
        self.base = base.rstrip("/")
        self.client = client

    async def reconcile(self, job):
        path = f"/ops/{job['kind']}/{job['key']}"
        response = await self.client.get(
            self.base + path, headers={"X-Signature": signature(path.encode())}
        )
        if response.status_code == 404:
            raw = json.dumps(job["payload"], sort_keys=True).encode()
            response = await self.client.put(
                self.base + path,
                content=raw,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": signature(path.encode() + b"\n" + raw),
                },
            )
        response.raise_for_status()
        verify(response.content, response.headers.get("X-Signature", ""))
        return response.json()["events"]


async def run_job(pool, ledger, handle, provider: Provider):
    async with pool.connection() as db:
        job = await ledger(db).due()
    if not job:
        return
    try:
        history = await provider.reconcile(job)
        async with pool.connection() as db:
            repo = ledger(db)
            locked = await repo.locked(job["kind"], job["key"])
            if not locked["done"]:
                await db.execute(
                    "UPDATE jobs SET due=now()+interval '2 seconds',failures=0 WHERE id=%s",
                    (job["id"],),
                )
            for event in history:
                await handle(repo, Outbox(db), event)
    except (
        httpx.HTTPError,
        DatabaseError,
        ValueError,
        TypeError,
        KeyError,
        Problem,
    ) as exc:
        async with pool.connection() as db:
            await db.execute(
                "UPDATE jobs SET failures=failures+1,due=now()+interval '60 seconds' WHERE id=%s",
                (job["id"],),
            )
            await log_error(db, job["kind"], job["key"], job["payload"]["order_id"], str(exc))


def webhook_routes(service, handle):
    r = APIRouter(prefix=f"/api/{service}/v1")

    @r.post("/webhook")
    async def webhook(request: Request):
        raw = await request.body()
        oid, op = None, "unknown"
        try:
            verify(raw, request.headers.get("X-Signature", ""))
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise TypeError("Invalid event")
            oid = data.get("order_id") if isinstance(data.get("order_id"), int) else None
            op = str(data.get("key", "unknown"))[:100]
            async with request.app.state.db.connection() as db:
                await handle(LEDGERS[service](db), Outbox(db), data)
        except (Problem, KeyError, ValueError, TypeError, IndexError) as exc:
            async with request.app.state.db.connection() as db:
                await log_error(db, "webhook", op, oid, str(exc))
            if isinstance(exc, Problem):
                raise
            raise Problem(422, "Некорректное событие поставщика")
        return {"ok": True}

    return r


def diagnostics(service):
    r = APIRouter(prefix=f"/api/{service}/v1/admin")

    @r.get("/exchange", dependencies=[Depends(require(Permission.INTEGRATIONS_READ))])
    async def journal(request: Request):
        async with request.app.state.db.connection() as db:
            errors = await fetch_all(db, "SELECT * FROM exchange_errors ORDER BY id DESC LIMIT 100")
            messages = await fetch_all(
                db,
                "SELECT m.id,m.kind FROM failed_messages f JOIN messages m ON m.id=f.message_id WHERE f.retries>=3",
            )
            jobs = []
            if service in {"payments", "delivery"}:
                keys = (
                    "kind,op_key AS key"
                    if service == "payments"
                    else "'delivery' AS kind,shipment_id::text AS key"
                )
                jobs = await fetch_all(
                    db,
                    f"""SELECT {keys},order_id::text FROM jobs
                    WHERE failures>3 AND NOT done""",
                )
            return {"errors": errors, "messages": messages, "jobs": jobs}

    @r.post("/replay/{message_id}", dependencies=[Depends(require(Permission.INTEGRATIONS_RETRY))])
    async def replay(message_id: str, request: Request):
        async with request.app.state.db.connection() as db:
            row = await fetch_one(
                db,
                "UPDATE failed_messages SET retries=0,due=now() WHERE message_id::text=%s RETURNING message_id AS id",
                (message_id,),
            )
            if not row:
                raise Problem(404, "Сообщение не найдено")
            return row

    @r.post("/retry/{kind}/{key}", dependencies=[Depends(require(Permission.INTEGRATIONS_RETRY))])
    async def retry(kind: str, key: str, request: Request):
        if service not in {"payments", "delivery"}:
            raise Problem(404, "Операция не найдена")
        async with request.app.state.db.connection() as db:
            row = await fetch_one(
                db,
                "UPDATE jobs SET failures=0,due=now() WHERE "
                + LEDGERS[service].lookup
                + " AND NOT done AND failures>3 RETURNING id",
                (kind, key),
            )
            if not row:
                raise Problem(409, "Операция недоступна для повтора")
            return {"key": key}

    return r
