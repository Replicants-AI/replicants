"""Transport supplied by the desktop Room during a public lookup."""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any, Protocol


class PublicRead(Protocol):
    async def get(self, url: str, kind: str) -> Any: ...

    async def pdf(self, url: str, pages: str) -> dict: ...


public_read: ContextVar[PublicRead | None] = ContextVar('public_read', default=None)
