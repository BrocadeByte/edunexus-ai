from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings


class Database:
    def __init__(self, settings: Settings) -> None:
        """初始化当前对象及其依赖资源。"""
        self.engine: AsyncEngine = create_async_engine(
            settings.database_url,
            echo=settings.database_echo,
            pool_pre_ping=not settings.database_url.startswith("mysql+asyncmy"),
        )
        self.session_factory = async_sessionmaker(
            self.engine, expire_on_commit=False, class_=AsyncSession
        )

    async def dispose(self) -> None:
        """初始化或释放异步数据库连接资源。"""
        await self.engine.dispose()

    async def session(self) -> AsyncIterator[AsyncSession]:
        """初始化或释放异步数据库连接资源。"""
        async with self.session_factory() as session:
            yield session
