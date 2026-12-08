from dataclasses import dataclass
from typing import Protocol

from .permissions import Permission, permissions_for


class Problem(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Actor:
    id: int
    name: str
    role: str

    def can(self, permission: Permission) -> bool:
        return permission in permissions_for(self.role)


class Events(Protocol):
    async def emit(
        self, target: str, kind: str, operation: str, data: dict
    ) -> None: ...


class Jobs(Protocol):
    async def schedule(self, kind: str, key: str, data: dict) -> None: ...
    async def locked(self, kind: str, key: str) -> dict: ...
    async def record(self, event_id: str, payload: dict) -> bool: ...
    async def save(self, job: dict, done: bool) -> None: ...
