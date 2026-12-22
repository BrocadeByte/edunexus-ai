import asyncio
import json
from contextlib import suppress
from dataclasses import dataclass
from time import monotonic

import httpx
import structlog

from app.core.nacos_config import NacosSettings

logger = structlog.get_logger(__name__)


@dataclass
class CachedInstances:
    urls: list[str]
    fresh_until: float
    stale_until: float


class NacosRegistry:
    def __init__(self, settings: NacosSettings) -> None:
        """初始化当前对象及其依赖资源。"""
        self.settings = settings
        self.client = httpx.AsyncClient(
            base_url=settings.nacos_server_addr.rstrip("/"),
            timeout=httpx.Timeout(8.0, connect=3.0),
        )
        self.access_token: str | None = None
        self.registered = False
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._instance_cache: dict[str, CachedInstances] = {}
        self._instance_indexes: dict[str, int] = {}
        self._discovery_locks: dict[str, asyncio.Lock] = {}

    async def start(self) -> None:
        """管理 Nacos 服务注册、心跳和注销逻辑。"""
        if not self.settings.nacos_enabled:
            return
        login = await self.client.post(
            "/nacos/v1/auth/users/login",
            data={
                "username": self.settings.nacos_username,
                "password": self.settings.nacos_password,
            },
        )
        login.raise_for_status()
        self.access_token = login.json()["accessToken"]
        response = await self.client.post(
            "/nacos/v1/ns/instance", params=self._instance_params()
        )
        response.raise_for_status()
        if response.text.strip().lower() != "ok":
            raise RuntimeError(f"Nacos 注册失败: {response.text}")
        self.registered = True
        self._heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(), name="nacos-heartbeat"
        )
        logger.info("nacos_instance_registered", service=self.settings.nacos_service_name)

    async def resolve(self, service_name: str) -> str:
        """Resolve one healthy instance, using a short cache and round-robin selection."""
        if not self.settings.nacos_enabled:
            raise RuntimeError("Nacos service discovery is disabled")

        cached = self._instance_cache.get(service_name)
        now = monotonic()
        if cached is None or cached.fresh_until <= now:
            lock = self._discovery_locks.setdefault(service_name, asyncio.Lock())
            async with lock:
                cached = self._instance_cache.get(service_name)
                now = monotonic()
                if cached is None or cached.fresh_until <= now:
                    cached = await self._refresh_instances(service_name, cached, now)

        index = self._instance_indexes.get(service_name, 0) % len(cached.urls)
        self._instance_indexes[service_name] = index + 1
        return cached.urls[index]

    async def invalidate(self, service_name: str, instance_url: str) -> None:
        """Remove a failed instance so a retry can select another healthy host."""
        cached = self._instance_cache.get(service_name)
        if cached is None:
            return
        remaining = [url for url in cached.urls if url != instance_url]
        if remaining:
            cached.urls = remaining
            cached.fresh_until = monotonic() + self.settings.nacos_cache_ttl_seconds
        else:
            self._instance_cache.pop(service_name, None)
        self._instance_indexes[service_name] = 0

    # 从 Nacos 刷新健康、启用且权重有效的实例；刷新失败时仅在容忍期限内复用旧缓存。
    async def _refresh_instances(
        self,
        service_name: str,
        cached: CachedInstances | None,
        now: float,
    ) -> CachedInstances:
        try:
            response = await self.client.get(
                "/nacos/v1/ns/instance/list",
                params={
                    "serviceName": service_name,
                    "groupName": self.settings.nacos_group,
                    "namespaceId": self.settings.nacos_namespace,
                    "clusters": self.settings.nacos_cluster_name,
                    "healthyOnly": "true",
                    "accessToken": self.access_token,
                },
            )
            response.raise_for_status()
            hosts = response.json().get("hosts", [])
            urls = [
                f"http://{host['ip']}:{host['port']}"
                for host in hosts
                if host.get("healthy", True)
                and host.get("enabled", True)
                and host.get("weight", 1) > 0
            ]
            if not urls:
                raise RuntimeError(f"Nacos 中没有健康实例: {service_name}")
            refreshed = CachedInstances(
                urls=urls,
                fresh_until=now + self.settings.nacos_cache_ttl_seconds,
                stale_until=(
                    now
                    + self.settings.nacos_cache_ttl_seconds
                    + self.settings.nacos_stale_cache_seconds
                ),
            )
            self._instance_cache[service_name] = refreshed
            self._instance_indexes[service_name] = 0
            logger.info(
                "nacos_instances_discovered",
                service=service_name,
                instance_count=len(urls),
            )
            return refreshed
        except Exception:
            if cached is None or cached.stale_until <= now:
                logger.exception("nacos_service_discovery_failed", service=service_name)
                raise
            cached.fresh_until = now + min(1.0, self.settings.nacos_cache_ttl_seconds)
            logger.warning(
                "nacos_using_stale_instances",
                service=service_name,
                instance_count=len(cached.urls),
            )
            return cached

    async def close(self) -> None:
        """管理 Nacos 服务注册、心跳和注销逻辑。"""
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._heartbeat_task
        if self.registered:
            with suppress(Exception):
                response = await self.client.delete(
                    "/nacos/v1/ns/instance", params=self._instance_params()
                )
                response.raise_for_status()
                self.registered = False
        await self.client.aclose()

    def _instance_params(self) -> dict[str, str | int | float | None]:
        """管理 Nacos 服务注册、心跳和注销逻辑。"""
        return {
            "serviceName": self.settings.nacos_service_name,
            "groupName": self.settings.nacos_group,
            "namespaceId": self.settings.nacos_namespace,
            "clusterName": self.settings.nacos_cluster_name,
            "ip": self.settings.nacos_service_ip,
            "port": self.settings.nacos_service_port,
            "ephemeral": str(self.settings.nacos_ephemeral).lower(),
            "weight": 1.0,
            "metadata": json.dumps({"framework": "fastapi", "language": "python"}),
            "accessToken": self.access_token,
        }

    async def _heartbeat_loop(self) -> None:
        """管理 Nacos 服务注册、心跳和注销逻辑。"""
        beat = {
            "serviceName": self.settings.nacos_service_name,
            "groupName": self.settings.nacos_group,
            "cluster": self.settings.nacos_cluster_name,
            "ip": self.settings.nacos_service_ip,
            "port": self.settings.nacos_service_port,
            "scheduled": True,
            "weight": 1.0,
            "metadata": {"framework": "fastapi", "language": "python"},
        }
        while True:
            await asyncio.sleep(self.settings.nacos_heartbeat_interval_seconds)
            try:
                response = await self.client.put(
                    "/nacos/v1/ns/instance/beat",
                    params={
                        "serviceName": self.settings.nacos_service_name,
                        "groupName": self.settings.nacos_group,
                        "namespaceId": self.settings.nacos_namespace,
                        "ephemeral": str(self.settings.nacos_ephemeral).lower(),
                        "beat": json.dumps(beat, separators=(",", ":")),
                        "accessToken": self.access_token,
                    },
                )
                response.raise_for_status()
            except Exception:
                logger.exception("nacos_heartbeat_failed")
