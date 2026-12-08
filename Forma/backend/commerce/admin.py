from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from shared.admin_table import TableQuery, archive_filter, search_filter, table_page
from shared.contracts import Actor, Problem
from shared.db import Outbox, fetch_one
from shared.permissions import Permission
from shared.security import identity_get, require

from . import app as use
from .adapters import PgStore
from .dto import OrderEdit, StaffOrder
from .media import MAX_UPLOAD, upload_image

router = APIRouter(prefix="/api/commerce/v1/admin")
CatalogAdmin = Annotated[Actor, Depends(require(Permission.CATALOG_MANAGE))]
OrdersReader = Annotated[Actor, Depends(require(Permission.ORDERS_READ_ALL))]
OrdersWriter = Annotated[Actor, Depends(require(Permission.ORDERS_MANAGE))]
Version = Annotated[int, Query(gt=0)]


class ProductQuery(TableQuery):
    category: int | None = Field(default=None, gt=0)
    status: Literal["", "visible", "hidden", "available"] = ""


class OrderQuery(TableQuery):
    status: Literal["", "awaiting", "paid", "processing", "shipped", "completed", "cancelled"] = ""
    delivery: Literal["", "courier", "pickup"] = ""


class CategoryQuery(TableQuery):
    stock: Literal["", "populated", "empty"] = ""


CATEGORY_ITEMS = "(SELECT count(*) FROM products p WHERE p.category_id=c.id AND p.archived_at IS NULL)"


@router.get("/products/table")
async def products(request: Request, query: Annotated[ProductQuery, Query()], who: CatalogAdmin):
    filters = archive_filter(query, "p.archived_at")
    filters += search_filter(query, "p.name", "p.sku")
    if query.category is not None:
        filters.append(("p.category_id=%s", (query.category,)))
    statuses = {"visible": "p.active", "hidden": "NOT p.active", "available": "p.active AND p.stock>p.reserved"}
    if query.status:
        filters.append((statuses[query.status], ()))
    async with request.app.state.db.connection() as db:
        return await table_page(
            db, query, columns="""p.id,p.sku,p.name,p.price,p.image,p.active,p.category_id,
                                   p.stock-p.reserved AS available,p.archived_at,c.name AS category_name""",
            source="products p JOIN categories c ON c.id=p.category_id", filters=filters,
            sorts={"id": "p.id", "name": "lower(p.name)", "sku": "p.sku", "category": "lower(c.name)",
                   "price": "p.price", "available": "p.stock-p.reserved", "active": "p.active"},
        )


@router.get("/products/{pid}")
async def product(request: Request, pid: int, who: CatalogAdmin):
    async with request.app.state.db.connection() as db:
        row = (await PgStore(db).products([pid])).get(pid)
        if not row:
            raise Problem(404, "Товар не найден")
        return dict(row, available=row["stock"] - row["reserved"])


@router.delete("/products/{pid}")
async def archive_product(request: Request, pid: int, version: Version, who: CatalogAdmin):
    async with request.app.state.db.connection() as db:
        row = (await PgStore(db).products([pid], lock=True)).get(pid)
        check_edit(row, version)
        if row["reserved"]:
            raise Problem(409, "Сначала завершите заказы, для которых товар зарезервирован")
        await db.execute(
            "UPDATE products SET active=false,archived_at=now(),version=version+1 WHERE id=%s", (pid,)
        )
        return {"id": pid}


@router.post("/product-media", status_code=201)
async def upload(request: Request, who: CatalogAdmin):
    original = bytearray()
    async for chunk in request.stream():
        if len(original) + len(chunk) > MAX_UPLOAD:
            raise Problem(413, "Максимальный размер файла — 8 МБ")
        original.extend(chunk)
    path = await run_in_threadpool(upload_image, bytes(original))
    return {"image": path}


@router.get("/categories/table")
async def categories(request: Request, query: Annotated[CategoryQuery, Query()], who: CatalogAdmin):
    filters = archive_filter(query, "c.archived_at")
    filters += search_filter(query, "c.name")
    if query.stock:
        filters.append((CATEGORY_ITEMS + (" > 0" if query.stock == "populated" else " = 0"), ()))
    async with request.app.state.db.connection() as db:
        return await table_page(
            db, query, columns=f"c.id,c.name,c.archived_at,{CATEGORY_ITEMS} AS products",
            source="categories c", filters=filters,
            sorts={"id": "c.id", "name": "lower(c.name)", "products": CATEGORY_ITEMS},
        )


@router.get("/categories/{cid}")
async def category(request: Request, cid: int, who: CatalogAdmin):
    async with request.app.state.db.connection() as db:
        row = await fetch_one(db, f"SELECT c.*,{CATEGORY_ITEMS} AS products FROM categories c WHERE id=%s", (cid,))
        if not row:
            raise Problem(404, "Категория не найдена")
        return row


@router.get("/orders/table")
async def orders(request: Request, query: Annotated[OrderQuery, Query()], who: OrdersReader):
    filters = archive_filter(query, "o.archived_at")
    filters += search_filter(query, "o.id::text", "o.user_id::text", "a.recipient", "a.phone")
    if query.status:
        filters.append(("o.state=%s", (query.status,)))
    if query.delivery:
        filters.append(("a.method=%s", (query.delivery,)))
    async with request.app.state.db.connection() as db:
        return await table_page(
            db, query,
            columns="""o.id,o.user_id,o.state,o.total,o.created_at,o.archived_at,
                       a.recipient AS recipient,
                       a.method AS delivery""",
            source="orders o JOIN order_addresses a ON a.order_id=o.id", filters=filters,
            sorts={"id": "o.id", "created": "o.created_at", "total": "o.total", "state": "o.state",
                   "recipient": "lower(a.recipient)"},
        )


@router.get("/orders/{oid}")
async def order(request: Request, oid: int, who: OrdersReader):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).order(oid, lock=False)


@router.post("/orders", status_code=201)
async def create_order(request: Request, data: StaffOrder, who: OrdersWriter):
    buyer = await identity_get(request, f"/admin/users/{data.user_id}")
    if buyer.status_code == 404 or (buyer.status_code == 200 and buyer.json()["archived_at"]):
        raise Problem(422, "Выберите действующего пользователя")
    if buyer.status_code != 200:
        raise Problem(503, "Не удалось проверить покупателя")
    async with request.app.state.db.connection() as db:
        return await use.staff_checkout(PgStore(db), who.id, data)


def check_edit(row, version):
    if not row:
        raise Problem(404, "Запись не найдена")
    if row["archived_at"] or row["version"] != version:
        raise Problem(409, "Запись изменилась. Откройте актуальную карточку")


@router.put("/orders/{oid}")
async def change_order(request: Request, oid: int, data: OrderEdit, who: OrdersWriter):
    async with request.app.state.db.connection() as db:
        repo = PgStore(db)
        row = await repo.order(oid)
        check_edit(row, data.version)
        if row["state"] not in {"awaiting", "paid", "processing"} or row["shipment"]["requested"]:
            raise Problem(409, "Данные доставки уже нельзя изменить")
        if data.items is not None:
            await use.revise_order_items(repo, row, data.items)
        await repo.edit_details(row, data.address.model_dump())
        return {"id": oid}


@router.delete("/orders/{oid}")
async def archive_order(request: Request, oid: int, version: Version, who: OrdersWriter):
    async with request.app.state.db.connection() as db:
        repo = PgStore(db)
        row = await repo.order(oid)
        check_edit(row, version)
        if row["state"] in {"awaiting", "paid"}:
            await use.cancel(repo, Outbox(db), row)
            await repo.save_order(row)
        elif row["state"] not in {"cancelled", "completed"}:
            raise Problem(409, "Этот заказ уже в исполнении")
        await db.execute("UPDATE orders SET archived_at=now(),version=version+1 WHERE id=%s", (oid,))
        return {"id": oid}
