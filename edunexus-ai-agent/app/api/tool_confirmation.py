from typing import Annotated

from fastapi import APIRouter, Header, Request

from app.core.security import CurrentUserId
from app.schemas.tool_confirmation import ExecuteConfirmationRequest, ExecuteConfirmationResponse

router = APIRouter(prefix="/tool-confirmations", tags=["tool-confirmations"])


@router.post("/{confirmation_id}/execute")
async def execute_confirmation(
    confirmation_id: str,
    payload: ExecuteConfirmationRequest,
    request: Request,
    user_id: CurrentUserId,
    request_id: Annotated[str | None, Header(alias="X-Request-Id")] = None,
) -> ExecuteConfirmationResponse:
    """接收用户显式确认，并调用不向模型暴露的确定性执行流程。"""
    effective_request_id = request_id or request.headers.get("requestId")
    result = await request.app.state.tool_confirmation_service.execute(
        confirmation_id,
        payload.confirmation_token,
        user_id,
        effective_request_id or confirmation_id,
    )
    return ExecuteConfirmationResponse(
        confirmationId=confirmation_id, status="SUCCEEDED", result=result
    )