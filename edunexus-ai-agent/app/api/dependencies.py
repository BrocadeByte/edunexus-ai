from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession


async def db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """为接口请求提供数据库 AsyncSession，退出上下文时关闭；它不是聊天会话编号。"""
    async with request.app.state.database.session_factory() as session:
        yield session
