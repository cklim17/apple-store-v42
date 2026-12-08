import os
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import OperationalError, errors
from redis.asyncio import Redis

from .contracts import Problem
from .db import connection_pool
from .telemetry import install


def application(service: str):
    prefix = f"/api/{service}/v1"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with AsyncExitStack() as stack:
            app.state.db = await stack.enter_async_context(connection_pool())
            app.state.http = await stack.enter_async_context(
                httpx.AsyncClient(timeout=5)
            )
            if service == "identity":
                app.state.redis = await stack.enter_async_context(
                    Redis.from_url(
                        os.environ["REDIS_URL"],
                        socket_timeout=5,
                        socket_connect_timeout=5,
                    )
                )
            yield

    app = FastAPI(
        title=f"Forma · {service}",
        version="1",
        docs_url=prefix + "/docs",
        openapi_url=prefix + "/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def csrf(request: Request, call_next):
        # Cross-origin scripts need a permitted CORS preflight to send this header.
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.url.path != prefix + "/webhook"
            and request.headers.get("X-Store-Request") != "1"
        ):
            return JSONResponse(
                {"detail": "Отсутствует заголовок защиты запроса"}, status_code=403
            )
        return await call_next(request)

    @app.exception_handler(Problem)
    async def problem(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        issues = [
            {key: issue[key] for key in ("loc", "msg", "type")}
            for issue in exc.errors()
        ]
        return JSONResponse({"detail": issues}, status_code=422)

    @app.exception_handler(errors.UniqueViolation)
    @app.exception_handler(errors.ForeignKeyViolation)
    async def duplicate(request, exc):
        return JSONResponse(
            {"detail": "Запись уже существует или используется"}, status_code=409
        )

    @app.exception_handler(OperationalError)
    async def unavailable(request, exc):
        return JSONResponse(
            {"detail": "Хранилище временно недоступно"}, status_code=503
        )

    @app.get("/live", include_in_schema=False)
    async def live():
        return {"service": service}

    @app.get("/ready", include_in_schema=False)
    async def ready(request: Request):
        async with request.app.state.db.connection() as db:
            await db.execute("SELECT id FROM outbox LIMIT 0")
        if service == "identity":
            await request.app.state.redis.ping()
        return {"ready": True}

    install(app, service)
    return app
