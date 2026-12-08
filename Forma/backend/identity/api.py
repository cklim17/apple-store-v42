import os
import secrets
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from redis import RedisError
from shared.contracts import Problem
from shared.db import Outbox
from shared.http import application
from shared.permissions import Permission, permissions_for
from shared.security import require

from . import app as use
from .admin import routes as admin_routes
from .adapters import TTL, PgUsers, RedisChallenges, RedisSessions
from .domain import OAUTH_TTL, destination
from .dto import EmailLogin, MagicLogin, MagicRequestResult, Token
from .providers import SMTPLoginMailer, public_origin, yandex_provider

app = application("identity")
PREFIX = "/api/identity/v1"
router = APIRouter(prefix=PREFIX)
STATE_COOKIE = "forma_yandex"
STATE_PATH = PREFIX + "/yandex"
OAUTH_ERROR = "/?signin=yandex#login"


@app.exception_handler(RedisError)
async def redis_unavailable(request, exc):
    return JSONResponse({"detail": "Хранилище сеансов недоступно"}, status_code=503)


async def issue_session(request: Request, response: Response, uid: int):
    sessions = RedisSessions(request.app.state.redis)
    token = await sessions.create(uid)
    await sessions.remove(request.cookies.get("sid", ""))
    response.set_cookie(
        "sid", token, httponly=True, secure=True, samesite="strict", max_age=TTL
    )
    response.headers["Cache-Control"] = "no-store"


@router.get("/auth/options", dependencies=[Depends(require(Permission.SIGN_IN))])
async def auth_options(request: Request):
    return {
        "yandex": yandex_provider(request.app.state.http) is not None,
        "mailbox": os.environ.get("AUTH_MAILBOX_URL"),
    }


@router.post("/magic/request", status_code=202, response_model_exclude_none=True,
             dependencies=[Depends(require(Permission.SIGN_IN))])
async def request_magic(
    data: EmailLogin, request: Request, response: Response
) -> MagicRequestResult:
    origin = public_origin()
    link = await use.send_link(
        data,
        RedisChallenges(request.app.state.redis),
        SMTPLoginMailer(),
        origin,
    )
    response.headers["Cache-Control"] = "no-store"
    local = urlsplit(origin)
    if (
        os.environ.get("AUTH_DEBUG_MAGIC_LINK") == "1"
        and os.environ.get("AUTH_SMTP_HOST") == "mailpit"
        and local.hostname in {"localhost", "127.0.0.1", "::1"}
        and request.headers.get("origin") == origin
        and request.headers.get("host") == local.netloc
    ):
        return MagicRequestResult(debug_link=link)
    return MagicRequestResult()


@router.post("/magic/verify", dependencies=[Depends(require(Permission.SIGN_IN))])
async def verify_magic(data: MagicLogin, request: Request, response: Response):
    challenge = await RedisChallenges(request.app.state.redis).take("magic", data.token)
    if not challenge:
        raise Problem(400, "Ссылка истекла или уже использована")
    async with request.app.state.db.connection() as db:
        uid = await use.apply_email(challenge["email"], PgUsers(db), Outbox(db))
    await issue_session(request, response, uid)
    return {"next": challenge["next"]}


@router.get("/yandex/start", dependencies=[Depends(require(Permission.SIGN_IN))])
async def start_yandex(
    request: Request,
    return_to: Annotated[str, Query(max_length=32, alias="next")] = "orders",
):
    provider = yandex_provider(request.app.state.http)
    if provider is None:
        raise Problem(503, "Вход через Яндекс пока не настроен")
    challenges = RedisChallenges(request.app.state.redis)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    await challenges.save(
        "yandex",
        state,
        {"verifier": verifier, "next": destination(return_to)},
        OAUTH_TTL,
    )
    response = RedirectResponse(provider.authorize(state, verifier), status_code=303)
    response.set_cookie(
        STATE_COOKIE,
        state,
        httponly=True,
        secure=True,
        samesite="lax",
        path=STATE_PATH,
        max_age=OAUTH_TTL,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/yandex/callback", dependencies=[Depends(require(Permission.SIGN_IN))])
async def finish_yandex(
    request: Request,
    state: Token | None = None,
    code: Annotated[str | None, Query(max_length=512)] = None,
):
    response = RedirectResponse(OAUTH_ERROR, status_code=303)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    cookie = request.cookies.get(STATE_COOKIE, "")
    if not state or not secrets.compare_digest(state.encode(), cookie.encode()):
        return response
    response.delete_cookie(
        STATE_COOKIE, httponly=True, secure=True, samesite="lax", path=STATE_PATH
    )
    challenge = await RedisChallenges(request.app.state.redis).take("yandex", state)
    provider = yandex_provider(request.app.state.http)
    if not code or not challenge or provider is None:
        return response
    try:
        profile = await provider.exchange(code, challenge["verifier"])
    except Problem:
        return response
    try:
        async with request.app.state.db.connection() as db:
            uid = await use.apply_yandex(profile, PgUsers(db), Outbox(db))
    except Problem as exc:
        if exc.status != 403:
            raise
        return response
    await issue_session(request, response, uid)
    response.headers["Location"] = "/#" + challenge["next"]
    return response


async def session_actor(request: Request):
    async with request.app.state.db.connection() as db:
        return await use.validate(
            request.cookies.get("sid", ""),
            PgUsers(db),
            RedisSessions(request.app.state.redis),
        )


@router.get("/session")
async def session(request: Request, response: Response):
    who = await session_actor(request)
    response.headers["Cache-Control"] = "no-store"
    return {
        "id": who.id, "name": who.name, "role": who.role,
        "permissions": sorted(permissions_for(who.role)),
    }


@router.get("/permissions")
async def capabilities(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        who = await session_actor(request)
    except Problem as exc:
        if exc.status != 401:
            raise
        role = "anonymous"
    else:
        role = who.role
    return {"role": role, "permissions": sorted(permissions_for(role))}


@app.get("/observability/auth", include_in_schema=False)
async def observability_access(request: Request):
    who = await session_actor(request)
    if not who.can(Permission.GRAFANA_VIEW):
        raise Problem(403, "Недостаточно прав")
    return Response(status_code=204, headers={
        "Cache-Control": "no-store",
        "X-Forma-Principal": f"forma-{who.id}",
    })


@router.post("/logout")
async def logout(request: Request, response: Response):
    await RedisSessions(request.app.state.redis).remove(request.cookies.get("sid", ""))
    response.delete_cookie("sid", secure=True, httponly=True, samesite="strict")
    return {"ok": True}


router.include_router(admin_routes(session_actor))
app.include_router(router)
