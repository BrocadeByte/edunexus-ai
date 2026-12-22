from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError


async def current_user_id(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> int:
    """加载、校验或转换服务的基础配置与上下文。"""
    raw_user_id = request.headers.get(settings.trusted_user_header)
    if raw_user_id is None and settings.app_env in {"local", "test"}:
        raw_user_id = str(settings.dev_user_id) if settings.dev_user_id is not None else None
    if raw_user_id is None:
        if settings.auth_required:
            raise UnauthorizedError()
        return 0
    try:
        user_id = int(raw_user_id)
    except ValueError as exc:
        raise UnauthorizedError("用户身份格式不正确") from exc
    if user_id <= 0:
        raise UnauthorizedError("用户身份格式不正确")
    return user_id


CurrentUserId = Annotated[int, Depends(current_user_id)]
