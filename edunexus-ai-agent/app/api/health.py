from fastapi import APIRouter, Request

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    return {"status": "UP", "service": "ai-agent-service"}


@router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    """检查服务注册和 Redis 运行状态存储是否就绪。"""
    registry = request.app.state.nacos_registry
    run_store = request.app.state.run_store
    registered = registry.registered
    nacos_ready = registered or not registry.settings.nacos_enabled
    redis_ready = await run_store.ready()
    ready_state = nacos_ready and redis_ready
    return {
        "status": "UP" if ready_state else "DOWN",
        "nacos": (
            "registered"
            if registered
            else "disabled"
            if not registry.settings.nacos_enabled
            else "not-registered"
        ),
        "redis": (
            "connected"
            if run_store.redis_enabled and redis_ready
            else "unavailable"
            if run_store.redis_enabled
            else "disabled"
        ),
    }