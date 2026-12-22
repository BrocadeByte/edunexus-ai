from uuid import uuid4

from fastapi import APIRouter, Request

from app.graph.state import AgentState

router = APIRouter(prefix="/scaffold", tags=["scaffold"])


@router.post("/graph")
async def graph_smoke(request: Request, question: str = "hello") -> AgentState:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    return await request.app.state.graph.ainvoke(
        {
            "request_id": uuid4().hex,
            "session_id": "scaffold",
            "user_id": 0,
            "question": question,
        }
    )
