from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z0-9]+$",
    ),
]
Token = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]
Route = Annotated[str, StringConstraints(max_length=32)]


class EmailLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    next: Route = "orders"


class MagicRequestResult(BaseModel):
    ok: bool = True
    debug_link: str | None = None


class MagicLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Token


class YandexProfile(BaseModel):
    id: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,32}$")]
    client_id: str
    real_name: str | None = None
    display_name: str | None = None
    login: str | None = None
