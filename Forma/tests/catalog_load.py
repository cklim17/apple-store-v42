"""QA-01 against the local Compose deployment. Adds a temporary catalog fixture using a unique SKU prefix."""

import argparse
import asyncio
import json
import math
import os
import ssl
import subprocess
from collections import Counter
from contextlib import AsyncExitStack
from pathlib import Path
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
CATALOG = "https://127.0.0.1:8443/api/commerce/v1/catalog"
SIZE = 10_000
SESSIONS = 50
RATE = 10


def sql(query):
    return subprocess.check_output(
        [
            "docker", "compose", "exec", "-T", "pg-commerce",
            "psql",
            "-U",
            "postgres",
            "-d",
            "commerce",
            "-XAtq",
            "-v",
            "ON_ERROR_STOP=1",
        ],
        input=query,
        text=True,
    ).strip()


def setup(marker):
    if int(sql("SELECT count(*) FROM products WHERE active;")) >= SIZE:
        raise RuntimeError(
            "The live catalog must have fewer than 10000 active products"
        )
    total = sql(f"""
        BEGIN;
        WITH new_category AS (
            INSERT INTO categories(name) VALUES ('{marker}') RETURNING id
        )
        INSERT INTO products(category_id,sku,name,description,price,stock,active)
        SELECT id, '{marker}-'||n, 'Товар нагрузки '||n, 'QA-01', 100, 1, true
        FROM new_category, generate_series(
            1, {SIZE}-(SELECT count(*)::int FROM products WHERE active)
        ) AS n;
        COMMIT;
        SELECT count(*) FROM products WHERE active;
    """)
    if int(total) != SIZE:
        raise RuntimeError("The QA-01 fixture does not have exactly 10000 products")


def cleanup(marker):
    sql(f"""BEGIN;
        DELETE FROM products WHERE sku LIKE '{marker}-%';
        DELETE FROM categories WHERE name='{marker}';
        COMMIT;""")


async def sample(clients, seconds):
    loop = asyncio.get_running_loop()
    start = loop.time()

    async def request(number):
        begin = loop.time()
        try:
            response = await clients[number % SESSIONS].get(
                CATALOG, params={"page": number % (SIZE // 20) + 1}
            )
            response.raise_for_status()
            body = response.json()
            outcome = (
                "ok"
                if len(body["items"]) == 20 and body["total"] == SIZE
                else "unexpected_catalog"
            )
        except httpx.HTTPStatusError as exc:
            outcome = f"HTTP_{exc.response.status_code}"
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            outcome = type(exc).__name__
        return loop.time() - begin, outcome

    tasks = []
    for number in range(seconds * RATE):
        await asyncio.sleep(max(0, start + number / RATE - loop.time()))
        tasks.append(asyncio.create_task(request(number)))
    await asyncio.sleep(max(0, start + seconds - loop.time()))
    return await asyncio.gather(*tasks)


async def measure(warmup, duration):
    tls = ssl.create_default_context(cafile=str(ROOT / ".local/localhost.crt"))
    async with AsyncExitStack() as stack:
        clients = [
            await stack.enter_async_context(
                httpx.AsyncClient(
                    verify=tls,
                    timeout=5,
                    trust_env=False,
                    limits=httpx.Limits(max_connections=1, keepalive_expiry=30),
                )
            )
            for _ in range(SESSIONS)
        ]
        if warmup:
            await sample(clients, warmup)
        print("QA-01 measuring", flush=True)
        results = await sample(clients, duration)
    elapsed = sorted(t for t, outcome in results if outcome == "ok")
    within_limit = sum(t <= 3 and outcome == "ok" for t, outcome in results)
    summary = {
        "products": SIZE,
        "sessions": SESSIONS,
        "requests_per_second": RATE,
        "warmup_seconds": warmup,
        "measurement_seconds": duration,
        "requests": len(results),
        "errors": len(results) - len(elapsed),
        "error_types": dict(
            Counter(outcome for _, outcome in results if outcome != "ok")
        ),
        "within_3s_pct": 100 * within_limit / len(results),
        "successful_p95_ms": (
            round(1000 * elapsed[math.ceil(0.95 * len(elapsed)) - 1], 1)
            if elapsed
            else None
        ),
    }
    print(json.dumps(summary), flush=True)
    return 0 if summary["within_3s_pct"] >= 95 else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--warmup-seconds", type=int, default=300)
    parser.add_argument("--measure-seconds", type=int, default=900)
    args = parser.parse_args()
    if args.warmup_seconds < 0 or args.measure_seconds < 1:
        parser.error("Use a nonnegative warmup and a positive measurement duration")
    marker = "forma-qa01-" + uuid4().hex
    try:
        setup(marker)
        print("QA-01 fixture ready", flush=True)
        return asyncio.run(measure(args.warmup_seconds, args.measure_seconds))
    finally:
        cleanup(marker)


if __name__ == "__main__":
    raise SystemExit(main())
