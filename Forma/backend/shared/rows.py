"""Map wire values to typed PostgreSQL columns. Table and column names come from code."""

from datetime import datetime
from uuid import UUID

from psycopg import sql


def insert(table, fields, suffix=""):
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ").format(
        sql.Identifier(table),
        sql.SQL(",").join(map(sql.Identifier, fields)),
        sql.SQL(",").join(sql.Placeholder() for _ in fields),
    )
    return query + sql.SQL(suffix), tuple(fields.values())


def wire(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def present(row):
    return {k: wire(v) for k, v in row.items() if v is not None}


def address_fields(address):
    contact = {k: address[k] for k in ("recipient", "phone")}
    if "pickup_point" in address:
        point = address["pickup_point"]
        return dict(
            contact,
            method="pickup",
            point_id=point["id"],
            city=point["city"],
            full_address=point["full_address"],
        )
    return dict(
        contact,
        method="courier",
        city=address["city"],
        street=address["street"],
        house=address["house"],
        apartment=address.get("apartment"),
        postal=address.get("postal"),
    )


def address_value(row):
    contact = {k: row[k] for k in ("recipient", "phone")}
    if row["method"] == "pickup":
        return dict(
            contact,
            pickup_point={"id": row["point_id"], "city": row["city"], "full_address": row["full_address"]},
        )
    return dict(contact, **{k: row[k] for k in ("city", "street", "house", "apartment", "postal")})


def item_fields(item):
    return dict(
        product_id=item["id"],
        name_at_purchase=item["name"],
        image_at_purchase=item.get("image", ""),
        unit_price=item["price"],
        quantity=item["quantity"],
    )


def item_value(row):
    return dict(
        id=row["product_id"],
        name=row["name_at_purchase"],
        image=row["image_at_purchase"],
        price=row["unit_price"],
        quantity=row["quantity"],
    )


def snapshot_rows(prefix, owner, ident, address, items):
    yield insert(prefix + "_addresses", {owner: ident, **address_fields(address)})
    for item in items:
        yield insert(prefix + "_items", {owner: ident, **item_fields(item)})
