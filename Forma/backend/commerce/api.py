from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from shared.contracts import Actor, Problem
from shared.db import Outbox
from shared.http import application
from shared.integrations import diagnostics
from shared.permissions import Permission
from shared.security import actor, require

from . import app as use
from .admin import router as admin_router
from .adapters import PgStore, public_product
from .dto import CartItem, CartMerge, Category, Checkout, Command, Fulfillment, Product

app = application("commerce")
r = APIRouter(prefix="/api/commerce/v1")
User = Annotated[Actor, Depends(actor)]
CartReader = Annotated[Actor, Depends(require(Permission.CART_READ))]
CartWriter = Annotated[Actor, Depends(require(Permission.CART_WRITE))]
OrderCreator = Annotated[Actor, Depends(require(Permission.ORDERS_CREATE))]
OrderReader = Annotated[Actor, Depends(require(Permission.ORDERS_READ_OWN))]
OrderStaff = Annotated[Actor, Depends(require(Permission.ORDERS_READ_ALL))]
FulfillmentStaff = Annotated[Actor, Depends(require(Permission.ORDERS_MANAGE))]
CatalogStaff = Annotated[Actor, Depends(require(Permission.CATALOG_MANAGE))]
catalog_access = [Depends(require(Permission.CATALOG_READ))]


@r.get("/catalog", dependencies=catalog_access, include_in_schema=False)
@r.get("/products", dependencies=catalog_access)
async def catalog(
    request: Request,
    q: str = Query("", max_length=200),
    category: int | None = None,
    minimum: int | None = Query(None, ge=0),
    maximum: int | None = Query(None, ge=0),
    available: bool = False,
    page: int | None = Query(None, ge=1, le=1000000),
    cursor: int | None = Query(None, ge=1, le=2**63 - 1),
):
    if minimum is not None and maximum is not None and minimum > maximum:
        raise Problem(422, "Минимальная цена выше максимальной")
    if page is not None and cursor is not None:
        raise Problem(422, "Передайте только один параметр пагинации")
    async with request.app.state.db.connection() as db:
        return await PgStore(db).catalog(
            q, category, minimum, maximum, available, page, cursor
        )


@r.get("/catalog/{pid}", dependencies=catalog_access, include_in_schema=False)
@r.get("/products/{pid}", dependencies=catalog_access)
async def product(request: Request, pid: int):
    async with request.app.state.db.connection() as db:
        item = (await PgStore(db).products([pid])).get(pid)
        if not item or not item["active"]:
            raise Problem(404, "Товар не найден")
        return public_product(item)


@r.get("/categories", dependencies=catalog_access)
async def categories(request: Request):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).categories()


@r.get("/cart")
async def cart(request: Request, who: CartReader):
    async with request.app.state.db.connection() as db:
        return await use.cart_view(PgStore(db), who.id)


@r.put("/cart/{pid}", include_in_schema=False)
@r.put("/cart/items/{pid}")
async def set_item(request: Request, pid: int, data: CartItem, who: CartWriter):
    async with request.app.state.db.connection() as db:
        return await use.set_item(PgStore(db), who.id, pid, data.quantity)


@r.delete("/cart/{pid}", include_in_schema=False)
@r.delete("/cart/items/{pid}")
async def remove(request: Request, pid: int, who: CartWriter):
    async with request.app.state.db.connection() as db:
        return await use.set_item(PgStore(db), who.id, pid, None)


@r.post("/cart/merge", include_in_schema=False)
@r.post("/cart/merges")
async def merge_cart(request: Request, data: CartMerge, who: CartWriter):
    async with request.app.state.db.connection() as db:
        return await use.merge_cart(PgStore(db), who.id, data)


@r.post("/orders", status_code=201)
async def checkout(request: Request, data: Checkout, who: OrderCreator):
    async with request.app.state.db.connection() as db:
        return await use.checkout(PgStore(db), who.id, data)


@r.get("/orders")
async def history(request: Request, who: OrderReader):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).orders(who.id)


@r.get("/orders/{oid}")
async def details(request: Request, oid: int, who: OrderReader):
    async with request.app.state.db.connection() as db:
        row = await PgStore(db).order(oid, lock=False)
        if not who.can(Permission.ORDERS_READ_ALL) and (
            row["user_id"] != who.id or (row["archived_at"] and row["state"] != "completed")
        ):
            raise Problem(404, "Заказ не найден")
        return row


@r.post("/orders/{oid}/payments")
async def start_payment(request: Request, oid: int, data: Command, who: User):
    return await act(request, oid, "pay", data, who)


@r.post("/orders/{oid}/cancellations")
async def cancel_order(request: Request, oid: int, data: Command, who: User):
    return await act(request, oid, "cancel", data, who)


@r.post("/orders/{oid}/fulfillment/transitions")
async def transition_order(request: Request, oid: int, data: Fulfillment, who: FulfillmentStaff):
    return await act(request, oid, data.action, data, who)


@r.post("/orders/{oid}/{action}", include_in_schema=False)
async def act(
    request: Request,
    oid: int,
    action: Literal["pay", "cancel", "process", "ship"],
    data: Command,
    who: User,
):
    async with request.app.state.db.connection() as db:
        return await use.command(
            PgStore(db), Outbox(db), who, oid, action, str(data.key)
        )


@r.get("/admin/orders")
async def all_orders(request: Request, who: OrderStaff):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).orders()


@r.get("/admin/products")
async def products(request: Request, who: CatalogStaff):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).stock_list()


@r.post("/admin/products", status_code=201, include_in_schema=False)
@r.post("/products", status_code=201)
async def create_product(request: Request, data: Product, who: CatalogStaff):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).save_product(None, data)


@r.put("/admin/products/{pid}", include_in_schema=False)
@r.put("/products/{pid}")
async def change_product(request: Request, pid: int, data: Product, who: CatalogStaff):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).save_product(pid, data)


@r.post("/admin/categories", status_code=201, include_in_schema=False)
@r.post("/categories", status_code=201)
async def add_category(request: Request, data: Category, who: CatalogStaff):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).create_category(data.name)


@r.put("/admin/categories/{cid}", include_in_schema=False)
@r.put("/categories/{cid}")
async def rename(request: Request, cid: int, data: Category, who: CatalogStaff):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).change_category(cid, data.version, data.name)


@r.delete("/admin/categories/{cid}", include_in_schema=False)
@r.delete("/categories/{cid}")
async def delete(request: Request, cid: int, who: CatalogStaff, version: int = Query(gt=0)):
    async with request.app.state.db.connection() as db:
        return await PgStore(db).change_category(cid, version)


app.include_router(r)
app.include_router(admin_router)


app.include_router(diagnostics("commerce"))
