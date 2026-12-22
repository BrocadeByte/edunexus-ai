from typing import Any

from pydantic import BaseModel, Field


class ExecuteConfirmationRequest(BaseModel):
    """用户执行写操作时提交的一次性确认令牌。"""

    confirmation_token: str = Field(alias="confirmationToken", min_length=20, max_length=200)


class ExecuteConfirmationResponse(BaseModel):
    """确定性写操作成功后的确认状态和业务结果。"""

    confirmation_id: str = Field(alias="confirmationId")
    status: str
    result: dict[str, Any]