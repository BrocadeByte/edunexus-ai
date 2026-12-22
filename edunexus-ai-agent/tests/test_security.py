from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.core.security import current_user_id


async def test_user_id_is_read_from_gateway_header() -> None:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    request = SimpleNamespace(headers={"user-info": "42"})
    assert await current_user_id(request, Settings(_env_file=None)) == 42


async def test_invalid_gateway_header_is_rejected() -> None:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    request = SimpleNamespace(headers={"user-info": "not-a-number"})
    with pytest.raises(UnauthorizedError):
        await current_user_id(request, Settings(_env_file=None))
