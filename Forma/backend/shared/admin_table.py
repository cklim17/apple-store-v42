from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .contracts import Problem
from .db import fetch_all, fetch_one


class TableQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    q: str = Field("", max_length=150)
    page: int = Field(1, ge=1, le=1_000_000)
    size: int = Field(20, ge=1, le=50)
    sort: str = Field("id", max_length=30)
    direction: Literal["asc", "desc"] = "desc"
    archive: Literal["current", "archived", "all"] = "current"


async def table_page(db, query, *, columns, source, filters, sorts):
    # All SQL fragments are defined by the resource, with only values supplied by the caller.
    column = sorts.get(query.sort)
    if not column:
        raise Problem(422, "Неизвестный столбец сортировки")
    where = " WHERE " + " AND ".join(clause for clause, _ in filters) if filters else ""
    params = [value for _, values in filters for value in values]
    count = await fetch_one(db, "SELECT count(*) AS total FROM " + source + where, params)
    total = count["total"]
    pages = max(1, (total + query.size - 1) // query.size)
    page = min(query.page, pages)
    direction = query.direction.upper()
    rows = await fetch_all(
        db,
        f"SELECT {columns} FROM {source}{where} ORDER BY {column} {direction} NULLS LAST, {sorts['id']} {direction} LIMIT %s OFFSET %s",
        [*params, query.size, (page - 1) * query.size],
    )
    return {"items": rows, "page": page, "size": query.size, "total": total}


def archive_filter(query, column):
    if query.archive == "all":
        return []
    return [(column + (" IS NULL" if query.archive == "current" else " IS NOT NULL"), ())]


def search_filter(query, *columns):
    if not query.q:
        return []
    return [("strpos(lower(concat_ws(' ', " + ", ".join(columns) + ")), lower(%s)) > 0", (query.q,))]
