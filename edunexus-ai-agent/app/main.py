import asyncio
import json
from contextlib import asynccontextmanager
from typing import AsyncIterator
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from langchain_openai import ChatOpenAI

from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.session import router as session_router
from app.api.tool_confirmation import router as tool_confirmation_router
from app.clients.course import CourseClient
from app.clients.learning import LearningClient
from app.clients.promotion import PromotionClient
from app.clients.search import SearchClient
from app.clients.trade import TradeClient
from app.core.config import get_settings
from app.core.errors import AiAgentError
from app.core.logging import configure_logging
from app.core.nacos_config import get_nacos_settings
from app.db.session import Database
from app.discovery.nacos_registry import NacosRegistry
from app.graph.builder import build_graph
from app.memory.run_store import RunStore
from app.memory.long_term import idle_loop
from app.memory.budget import ContextBudget
from app.tools.business import BusinessTools
from app.tools.confirmation import ToolConfirmationService
from app.tools.factory import build_tool_registry
from app.tools.governance import ToolExecutor

settings = get_settings()
nacos_settings = get_nacos_settings()
configure_logging(settings.debug)
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """管理应用启动与关闭期间的共享资源。"""
    registry = NacosRegistry(nacos_settings)
    database = Database(settings)
    resolver = registry.resolve if nacos_settings.nacos_enabled else None
    invalidator = registry.invalidate if nacos_settings.nacos_enabled else None
    discovery_args = (resolver, invalidator, nacos_settings.service_discovery_retries)
    clients = [
        CourseClient(settings.course_service_url, settings.service_timeout_seconds, settings.internal_service_token, "course-service", *discovery_args),
        SearchClient(settings.search_service_url, settings.service_timeout_seconds, settings.internal_service_token, "search-service", *discovery_args),
        TradeClient(settings.trade_service_url, settings.service_timeout_seconds, settings.internal_service_token, "trade-service", *discovery_args),
        LearningClient(settings.learning_service_url, settings.service_timeout_seconds, settings.internal_service_token, "learning-service", *discovery_args),
        PromotionClient(settings.promotion_service_url, settings.service_timeout_seconds, settings.internal_service_token, "promotion-service", *discovery_args),
    ]
    business_tools = BusinessTools(clients[0], clients[1], clients[2], clients[3], clients[4])
    tool_executor = ToolExecutor(build_tool_registry(business_tools), database.session_factory)
    confirmation_service = ToolConfirmationService(
        database.session_factory, clients[2], settings.tool_confirmation_ttl_seconds
    )
    redis = (
        Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=settings.redis_health_timeout_seconds,
            socket_timeout=settings.redis_health_timeout_seconds,
        )
        if settings.redis_url
        else None
    )
    run_store = RunStore(
        redis,
        settings.run_ttl_seconds,
        settings.redis_health_timeout_seconds,
        settings.redis_cancel_channel,
    )
    model = ChatOpenAI(model=settings.chat_model, api_key=settings.model_api_key,
                       base_url=settings.model_base_url, temperature=settings.model_temperature,
                       max_tokens=settings.context_output_reserved_tokens,
                       stream_usage=settings.model_stream_usage) if settings.model_api_key else None
    # 应用启动时创建的模型也供内部摘要使用，经接口层注入 ChatService.summary_model。
    app.state.context_model = model
    app.state.graph = build_graph(settings, model=model, tool_executor=tool_executor,
                                  confirmation_service=confirmation_service)
    # 提前提供各类工具定义，让 ContextBuilder 在读取历史前预留它们占用的输入空间。
    app.state.context_budget = ContextBudget(settings, schemas_by_agent={
        agent: tool_executor.registry.schemas_for(agent)
        for agent in ("recommend", "consult", "knowledge", "buy", "general")
    })
    app.state.database = database
    app.state.nacos_registry = registry
    app.state.run_store = run_store
    app.state.tool_confirmation_service = confirmation_service
    idle_task = None
    try:
        await run_store.open()
        await registry.start()
        logger.info("context_memory_config", enabled=settings.context_memory_enabled,
                    long_term_enabled=settings.long_term_memory_enabled,
                    model=settings.chat_model, model_stream_usage=settings.model_stream_usage)
        if settings.long_term_memory_enabled:
            idle_task = asyncio.create_task(idle_loop(database.session_factory, redis))
        yield
    finally:
        if idle_task:
            idle_task.cancel()
            await asyncio.gather(idle_task, return_exceptions=True)
        for client in clients:
            await client.close()
        await database.dispose()
        await registry.close()
        await run_store.close()


app = FastAPI(title="EduNexus AI Agent Python Service", version="0.1.0", lifespan=lifespan)
app.include_router(health_router)
app.include_router(chat_router)
app.include_router(session_router)
app.include_router(tool_confirmation_router)


def gateway_response(code: int, msg: str, data, request_id: str | None) -> JSONResponse:
    """构造与 Java 网关一致的统一响应对象。"""
    response = JSONResponse(
        status_code=200,
        content={"code": code, "msg": msg, "data": data, "requestId": request_id},
    )
    response.headers["IS_BODY_PROCESSED"] = "true"
    if request_id:
        response.headers["requestId"] = request_id
        response.headers["x-request-id"] = request_id
    return response


@app.middleware("http")
async def java_contract_compatibility(request: Request, call_next):
    """兼容 Java 网关的请求标识和响应包装契约。"""
    request_id = request.headers.get("requestId") or request.headers.get("x-request-id") or uuid4().hex
    structlog.contextvars.bind_contextvars(request_id=request_id)
    try:
        response = await call_next(request)
        response.headers["requestId"] = request_id
        response.headers["x-request-id"] = request_id
        is_gateway = request.headers.get("x-request-from") == "gateway"
        is_raw_response = request.url.path in {"/chat", "/chat/text"}
        is_processed = response.headers.get("IS_BODY_PROCESSED") == "true"
        if not is_gateway or is_raw_response or is_processed:
            return response

        body = b"".join([chunk async for chunk in response.body_iterator])
        data = json.loads(body) if body else None
        return gateway_response(200, "OK", data, request_id)
    finally:
        structlog.contextvars.clear_contextvars()


@app.exception_handler(AiAgentError)
async def handle_ai_agent_error(request: Request, exc: AiAgentError) -> JSONResponse:
    """执行当前函数对应的业务处理。"""
    logger.info("request_rejected", path=request.url.path, code=exc.code)
    request_id = request.headers.get("requestId") or request.headers.get("x-request-id")
    if request.headers.get("x-request-from") == "gateway":
        return gateway_response(exc.status_code, exc.message, None, request_id)
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message},
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """执行当前函数对应的业务处理。"""
    message = "|".join(error.get("msg", "请求参数格式错误") for error in exc.errors())
    request_id = request.headers.get("requestId") or request.headers.get("x-request-id")
    if request.headers.get("x-request-from") == "gateway":
        return gateway_response(400, message, None, request_id)
    return JSONResponse(status_code=422, content={"detail": exc.errors()})
