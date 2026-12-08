from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from shared.admin_table import TableQuery, archive_filter, search_filter, table_page
from shared.contracts import Actor, Problem
from shared.db import fetch_one
from shared.permissions import Permission


class UserQuery(TableQuery):
    role: Literal["", "customer", "admin"] = ""


class UserEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    role: Literal["customer", "admin"]
    version: int = Field(gt=0)


SOURCE = "users u LEFT JOIN yandex_accounts y ON y.user_id=u.id"
COLUMNS = """u.id,u.name,u.email,u.role,u.version,u.archived_at,
             u.created_at,(y.user_id IS NOT NULL) AS yandex"""


async def user_row(db, uid):
    row = await fetch_one(db, f"SELECT {COLUMNS} FROM {SOURCE} WHERE u.id=%s", (uid,))
    if not row:
        raise Problem(404, "Пользователь не найден")
    return row


async def check_mutation(db, actor, uid, version, *, revoke_admin=False):
    await db.execute("SELECT pg_advisory_xact_lock(385491411)")
    active = await fetch_one(db, "SELECT role FROM users WHERE id=%s AND archived_at IS NULL", (actor.id,))
    if not active or active["role"] != "admin":
        raise Problem(403, "Недостаточно прав")
    if actor.id == uid and revoke_admin:
        raise Problem(409, "Нельзя лишить себя доступа к администрированию")
    row = await user_row(db, uid)
    if row["archived_at"] or row["version"] != version:
        raise Problem(409, "Пользователь изменился. Откройте актуальную карточку")


def routes(session_actor):
    router = APIRouter(prefix="/admin/users")

    async def user_admin(who: Actor = Depends(session_actor)):
        if not who.can(Permission.USERS_MANAGE):
            raise Problem(403, "Недостаточно прав")
        return who

    @router.get("", dependencies=[Depends(user_admin)])
    async def users(request: Request, query: Annotated[UserQuery, Query()]):
        filters = archive_filter(query, "u.archived_at")
        filters += search_filter(query, "u.name", "u.email", "u.id::text")
        if query.role:
            filters.append(("u.role=%s", (query.role,)))
        async with request.app.state.db.connection() as db:
            return await table_page(
                db, query, columns=COLUMNS, source=SOURCE, filters=filters,
                sorts={"id": "u.id", "name": "lower(u.name)", "email": "lower(u.email)",
                       "role": "u.role", "created": "u.created_at"},
            )

    @router.get("/{uid}", dependencies=[Depends(user_admin)])
    async def user(request: Request, uid: int):
        async with request.app.state.db.connection() as db:
            return await user_row(db, uid)

    @router.put("/{uid}")
    async def update(request: Request, uid: int, data: UserEdit, who: Actor = Depends(user_admin)):
        async with request.app.state.db.connection() as db:
            await check_mutation(db, who, uid, data.version, revoke_admin=data.role != "admin")
            await db.execute(
                "UPDATE users SET name=%s,role=%s,version=version+1 WHERE id=%s",
                (data.name, data.role, uid),
            )
            return await user_row(db, uid)

    @router.delete("/{uid}")
    async def archive(request: Request, uid: int, version: Annotated[int, Query(gt=0)], who: Actor = Depends(user_admin)):
        async with request.app.state.db.connection() as db:
            await check_mutation(db, who, uid, version, revoke_admin=True)
            await db.execute("UPDATE users SET archived_at=now(),version=version+1 WHERE id=%s", (uid,))
            return {"id": uid}

    return router
