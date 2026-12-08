"""Local external system. It only knows its own operations and never accesses shop databases."""

import hmac
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from html import escape

import aiosqlite
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from shared.security import signature
from shared.telemetry import install

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
install(app, "provider")


@asynccontextmanager
async def database():
    async with aiosqlite.connect(
        os.environ.get("PROVIDER_DB", "/data/provider.sqlite"), timeout=5
    ) as db:
        db.row_factory = aiosqlite.Row
        yield db
        await db.commit()


async def operation(db, kind, key):
    async with db.execute(
        "SELECT * FROM operations WHERE kind=? AND key=?", (kind, key)
    ) as cursor:
        row = await cursor.fetchone()
    if not row:
        raise HTTPException(404)
    return row


def verify(request, value):
    if not hmac.compare_digest(
        signature(value), request.headers.get("X-Signature", "")
    ):
        raise HTTPException(403)


def history(row):
    data = json.loads(row["payload"])
    key, kind = row["key"], row["kind"]
    events = []

    def add(status, when, **fields):
        events.append(
            dict(
                key=key,
                kind=kind,
                external_id=kind + "-" + key,
                order_id=data["order_id"],
                event_id=kind + "-" + key + "-" + status,
                status=status,
                time=datetime.fromtimestamp(when, UTC).isoformat(),
                **fields,
            )
        )

    if kind == "delivery":
        for seq, status in enumerate(("accepted", "handed", "transit", "delivered"), 1):
            when = row["created"] + (seq - 1) * 8
            if time.time() >= when:
                add(status, when, seq=seq)
    else:
        fields = {
            "amount": data["amount"],
            "currency": data["currency"],
            "original_payment": data.get("external_id"),
        }
        add(
            "pending",
            row["created"],
            url="/bank/" + row["token"] if kind == "payment" else None,
            **fields,
        )
        if row["status"] != "pending":
            status = (
                "succeeded"
                if row["status"] == "succeeded_refund_declines"
                else row["status"]
            )
            add(status, row["settled"], **fields)
    raw = json.dumps({"events": events}).encode()
    return Response(
        raw, media_type="application/json", headers={"X-Signature": signature(raw)}
    )


@app.get("/ops/{kind}/{key}")
async def status(kind: str, key: str, request: Request):
    verify(request, request.url.path.encode())
    async with database() as db:
        return history(await operation(db, kind, key))


@app.put("/ops/{kind}/{key}")
async def create(kind: str, key: str, request: Request):
    raw = await request.body()
    verify(request, request.url.path.encode() + b"\n" + raw)
    if kind not in {"payment", "refund", "delivery"}:
        raise HTTPException(404)
    data = json.loads(raw)
    payload = json.dumps(data, sort_keys=True)
    async with database() as db:
        moment = time.time()
        status = await refund_status(db, data) if kind == "refund" else "pending"
        await db.execute(
            "INSERT OR IGNORE INTO operations VALUES(?,?,?,?,?,?,?)",
            (kind, key, payload, secrets.token_urlsafe(32), moment, moment, status),
        )
        row = await operation(db, kind, key)
        if row["payload"] != payload:
            raise HTTPException(409)
        return history(row)


async def refund_status(db, data):
    original = data["external_id"].removeprefix("payment-")
    payment = await operation(db, "payment", original)
    if (
        data.get("generation", 1) == 1
        and payment["status"] == "succeeded_refund_declines"
    ):
        return "declined"
    return "succeeded"


@app.get("/bank/{token}", response_class=HTMLResponse)
async def bank(token: str):
    async with (
        database() as db,
        db.execute(
            "SELECT * FROM operations WHERE token=? AND kind='payment'", (token,)
        ) as cursor,
    ):
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(404)
        data = json.loads(row["payload"])
    amount = f"{data['amount'] / 100:,.2f}".replace(",", " ")
    actions = '<p>Ответ сохранён.</p><a href="/#orders">Вернуться к заказам</a>'
    if row["status"] == "pending":
        actions = (
            '<form method="post"><button formaction="part/succeeded">Подтвердить оплату</button>'
            '<button formaction="part/declined">Отклонить</button>'
            '<button formaction="part/succeeded_refund_declines">Одобрить оплату с отказом первого возврата</button></form>'
        ).replace("part/", "/bank/" + escape(token) + "/")
    return HTMLResponse(
        f"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport"
        content="width=device-width,initial-scale=1"><title>Учебная касса</title>
        <link rel="stylesheet" href="/glass.css"><body class="cashier"><main class="glassSurface"><p>FORMA / Учебная касса</p>
        <h1>Заказ № {int(data["order_id"])}</h1><h2>{amount} ₽</h2><p>Демонстрационная операция без списания средств.</p>
        {actions}</main></html>""",
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
    )


@app.post("/bank/{token}/{decision}")
async def decide(token: str, decision: str, request: Request):
    if (
        decision not in {"succeeded", "declined", "succeeded_refund_declines"}
        or request.headers.get("Sec-Fetch-Site") == "cross-site"
    ):
        raise HTTPException(403)
    async with database() as db:
        async with db.execute(
            "SELECT status FROM operations WHERE token=? AND kind='payment'", (token,)
        ) as cursor:
            row = await cursor.fetchone()
        if not row:
            raise HTTPException(404)
        await db.execute(
            "UPDATE operations SET status=?,settled=? WHERE token=? AND status='pending'",
            (decision, time.time(), token),
        )
    return RedirectResponse("/#orders", status_code=303)


@app.get("/live")
@app.get("/ready")
async def ready():
    async with database() as db:
        await db.execute("SELECT key FROM operations LIMIT 0")
    return {"ok": True}
