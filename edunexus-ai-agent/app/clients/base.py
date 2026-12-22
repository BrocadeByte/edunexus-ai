from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import structlog

from app.core.errors import BusinessServiceError

logger = structlog.get_logger(__name__)

ServiceResolver = Callable[[str], Awaitable[str]]
InstanceInvalidator = Callable[[str, str], Awaitable[None]]


class ServiceClient:
    """统一封装内部微服务调用，并透传当前用户和请求链路信息。"""

    def __init__(
        self,
        base_url: str,
        timeout: float,
        internal_service_token: str | None = None,
        service_name: str | None = None,
        service_resolver: ServiceResolver | None = None,
        instance_invalidator: InstanceInvalidator | None = None,
        discovery_retries: int = 0,
    ) -> None:
        """创建带统一超时和内部服务凭证的异步 HTTP 客户端。"""
        headers = {"X-Internal-Service": "edunexus-ai-agent"}
        if internal_service_token:
            headers["X-Internal-Token"] = internal_service_token
        self.client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), timeout=timeout, headers=headers
        )
        self.service_name = service_name
        self.service_resolver = service_resolver
        self.instance_invalidator = instance_invalidator
        self.discovery_retries = discovery_retries

    async def close(self) -> None:
        """关闭底层连接池并释放网络资源。"""
        await self.client.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        user_id: int,
        request_id: str,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> Any:
        """发送内部请求，透传用户身份、请求 ID 和可选幂等键。"""
        headers = {"user-info": str(user_id), "X-Request-Id": request_id}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        response = await self._send_with_discovery(
            method,
            path,
            params=params,
            json=json,
            headers=headers,
            request_id=request_id,
        )
        if response.status_code >= 400:
            raise BusinessServiceError(
                _business_error_message(response), response.status_code
            )
        response.raise_for_status()
        if not response.content:
            return None
        payload = response.json()
        if isinstance(payload, dict) and "data" in payload and "code" in payload:
            if payload["code"] != 200:
                raise BusinessServiceError(payload.get("msg") or "内部业务服务调用失败")
            return payload["data"]
        return payload

    # 通过服务发现发送请求，对连接故障及网关错误按配置重试，并使失败实例缓存失效。
    async def _send_with_discovery(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None,
        json: dict[str, Any] | None,
        headers: dict[str, str],
        request_id: str,
    ) -> httpx.Response:
        attempts = self.discovery_retries + 1 if self.service_resolver else 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            instance_url: str | None = None
            try:
                request_url = path
                if self.service_name and self.service_resolver:
                    instance_url = await self.service_resolver(self.service_name)
                    request_url = f"{instance_url.rstrip('/')}/{path.lstrip('/')}"
                response = await self.client.request(
                    method, request_url, params=params, json=json, headers=headers
                )
                if response.status_code not in {502, 503, 504} or attempt + 1 >= attempts:
                    return response
                last_error = httpx.HTTPStatusError(
                    f"Upstream service returned {response.status_code}",
                    request=response.request,
                    response=response,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
                last_error = exc
                if attempt + 1 >= attempts:
                    raise

            logger.warning(
                "business_service_request_retry",
                service=self.service_name,
                instance=instance_url,
                attempt=attempt + 1,
                request_id=request_id,
                error_type=type(last_error).__name__,
            )
            if self.service_name and instance_url and self.instance_invalidator:
                await self.instance_invalidator(self.service_name, instance_url)

        assert last_error is not None
        raise last_error

    async def get(
        self,
        path: str,
        *,
        user_id: int,
        request_id: str,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """发送需要当前用户上下文的 GET 请求。"""
        return await self.request(
            "GET", path, user_id=user_id, request_id=request_id, params=params
        )

    async def post(
        self,
        path: str,
        *,
        user_id: int,
        request_id: str,
        json: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> Any:
        """发送需要当前用户上下文和可选幂等键的 POST 请求。"""
        return await self.request(
            "POST",
            path,
            user_id=user_id,
            request_id=request_id,
            json=json,
            idempotency_key=idempotency_key,
        )

def _response_error_message(response: httpx.Response) -> str:
    """从 JSON 包装或纯文本响应中提取可展示的业务错误。"""
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip() or "业务请求未通过"
    if isinstance(payload, dict):
        return str(payload.get("msg") or payload.get("message") or "业务请求未通过")
    if isinstance(payload, str):
        return payload
    return "业务请求未通过"


def _business_error_message(response: httpx.Response) -> str:
    """Expose handled business errors while hiding arbitrary upstream 5xx bodies."""
    body_processed = response.headers.get("IS_BODY_PROCESSED", "").lower() == "true"
    if response.status_code >= 500 and not body_processed:
        return "内部业务服务暂时不可用"
    return _response_error_message(response)[:500]
