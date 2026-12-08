import hashlib
import hmac
import os

import httpx
from fastapi import Depends, Request

from .contracts import Actor, Problem
from .permissions import Permission, PUBLIC
from .telemetry import propagation


async def identity_get(request: Request, path: str):
    token = request.cookies.get("sid")
    if not token:
        raise Problem(401, "Войдите в аккаунт")
    try:
        headers = {}
        propagation.inject(headers)
        session_request = httpx.Request(
            "GET",
            os.environ["IDENTITY_URL"] + "/api/identity/v1" + path,
            cookies={"sid": token},
            headers=headers,
        )
        response = await request.app.state.http.send(session_request)
    except httpx.RequestError:
        raise Problem(503, "Сервис учётных записей недоступен")
    return response


async def actor(request: Request) -> Actor:
    response = await identity_get(request, "/session")
    if response.status_code != 200:
        raise Problem(
            401 if response.status_code == 401 else 503, "Не удалось проверить сеанс"
        )
    data = response.json()
    return Actor(id=data["id"], name=data["name"], role=data["role"])


def enforce(who: Actor, permission: Permission) -> None:
    if not who.can(permission):
        raise Problem(403, "Недостаточно прав")


def require(permission: Permission):
    if permission in PUBLIC:
        async def public():
            return None

        return public

    async def authorized(who: Actor = Depends(actor)) -> Actor:
        enforce(who, permission)
        return who

    return authorized


def signature(body: bytes) -> str:
    return hmac.new(
        os.environ["PROVIDER_SECRET"].encode(), body, hashlib.sha256
    ).hexdigest()


def verify(body: bytes, given: str):
    if not hmac.compare_digest(signature(body), given):
        raise Problem(403, "Неверная подпись поставщика")
