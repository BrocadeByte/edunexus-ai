import httpx
import pytest

from app.clients.course import CourseClient
from app.core.nacos_config import NacosSettings
from app.core.errors import BusinessServiceError
from app.discovery.nacos_registry import NacosRegistry


# 验证 Nacos 仅选择健康且启用的实例，并按轮询顺序返回地址。
async def test_nacos_resolves_only_healthy_enabled_instances_round_robin() -> None:
    settings = NacosSettings(
        _env_file=None,
        nacos_enabled=True,
        nacos_namespace="test-namespace",
        nacos_service_ip="10.0.0.10",
        nacos_cache_ttl_seconds=30,
    )
    registry = NacosRegistry(settings)

    # 校验服务发现请求参数，并返回混合健康和启用状态的实例列表。
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["serviceName"] == "course-service"
        assert request.url.params["namespaceId"] == settings.nacos_namespace
        return httpx.Response(
            200,
            json={
                "hosts": [
                    {"ip": "10.0.0.1", "port": 8086, "healthy": True, "enabled": True},
                    {"ip": "10.0.0.2", "port": 8086, "healthy": True, "enabled": True},
                    {"ip": "10.0.0.3", "port": 8086, "healthy": False, "enabled": True},
                    {"ip": "10.0.0.4", "port": 8086, "healthy": True, "enabled": False},
                ]
            },
        )

    await registry.client.aclose()
    registry.client = httpx.AsyncClient(
        base_url=settings.nacos_server_addr.rstrip("/"),
        transport=httpx.MockTransport(handler),
    )
    try:
        assert await registry.resolve("course-service") == "http://10.0.0.1:8086"
        assert await registry.resolve("course-service") == "http://10.0.0.2:8086"
        assert await registry.resolve("course-service") == "http://10.0.0.1:8086"
    finally:
        await registry.close()


# 验证首个服务实例不可用时使其缓存失效并改用其他实例重试。
async def test_service_client_retries_another_discovered_instance() -> None:
    instances = iter(["http://10.0.0.1:8086", "http://10.0.0.2:8086"])
    invalidated: list[tuple[str, str]] = []

    # 校验服务名称，并按顺序返回两个模拟实例地址。
    async def resolve(service_name: str) -> str:
        assert service_name == "course-service"
        return next(instances)

    # 记录被标记失效的服务实例，供重试流程断言使用。
    async def invalidate(service_name: str, instance_url: str) -> None:
        invalidated.append((service_name, instance_url))

    # 模拟首个实例返回服务不可用，另一个实例返回有效课程数据。
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "10.0.0.1":
            return httpx.Response(503, request=request)
        return httpx.Response(
            200,
            request=request,
            json={"code": 200, "data": {"id": 7}},
        )

    client = CourseClient(
        "http://fallback:8086",
        1,
        service_name="course-service",
        service_resolver=resolve,
        instance_invalidator=invalidate,
        discovery_retries=1,
    )
    await client.client.aclose()
    client.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        result = await client.full_info(7, 42, "request-id")
    finally:
        await client.close()

    assert result == {"id": 7}
    assert invalidated == [("course-service", "http://10.0.0.1:8086")]


# 验证已标记为业务处理过的服务端错误保留原始业务提示。
async def test_service_client_preserves_handled_5xx_business_message() -> None:
    # 模拟带业务处理标记的课程不存在错误响应。
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            request=request,
            text="课程不存在",
            headers={"IS_BODY_PROCESSED": "true"},
        )

    client = CourseClient("http://course:8086", 1)
    await client.client.aclose()
    client.client = httpx.AsyncClient(
        base_url="http://course:8086", transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(BusinessServiceError) as exc_info:
            await client.full_info(7, 42, "request-id")
    finally:
        await client.close()

    assert exc_info.value.message == "课程不存在"
    assert exc_info.value.status_code == 500


# 验证未处理的服务端错误不将内部堆栈响应体暴露给调用方。
async def test_service_client_hides_unhandled_5xx_response_body() -> None:
    # 模拟包含内部堆栈文本但未经业务处理的服务端错误。
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, request=request, text="internal stack trace")

    client = CourseClient("http://course:8086", 1)
    await client.client.aclose()
    client.client = httpx.AsyncClient(
        base_url="http://course:8086", transport=httpx.MockTransport(handler)
    )
    try:
        with pytest.raises(BusinessServiceError) as exc_info:
            await client.full_info(7, 42, "request-id")
    finally:
        await client.close()

    assert exc_info.value.message == "内部业务服务暂时不可用"
