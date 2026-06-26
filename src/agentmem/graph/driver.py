from collections.abc import (
    AsyncIterator,
    Callable,
)
from contextlib import asynccontextmanager
from neo4j import (
    AsyncDriver,
    AsyncSession,
)
from typing import Any


class GraphSessionFactory:
    """Thin wrapper over an injected Neo4j async driver."""

    def __init__(self, driver: AsyncDriver, *, database: str | None = None) -> None:
        self._driver = driver
        self._database = database

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self._driver.session(database=self._database) as session:
            yield session

    async def execute_read(self, work: Callable[[AsyncSession], Any]) -> Any:
        async with self.session() as session:
            return await session.execute_read(work)

    async def execute_write(
            self,
            work: Callable[..., Any],
            *args: Any,
            **kwargs: Any,
    ) -> Any:
        async with self.session() as session:
            return await session.execute_write(work, *args, **kwargs)

    async def close(self) -> None:
        await self._driver.close()
