"""管理会话执行权和取消信号，避免同一会话的摘要、消息写入与删除互相覆盖。

有 Redis 时用带 request_id 的租约协调实例；无 Redis 时只在当前进程内互斥。
"""
import asyncio
from contextlib import suppress
from typing import Any

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from app.core.errors import AiAgentError


class SessionBusyError(AiAgentError):
    def __init__(self):
        """同一会话已有摘要/回答或删除任务在运行时，拒绝重入。"""
        super().__init__("该会话正在处理，请等待完成后重试", 409, "SESSION_BUSY")


class LeaseLostError(AiAgentError):
    def __init__(self):
        """当前请求失去会话执行权时，阻止继续调用模型或更新记忆。"""
        super().__init__("会话执行权已失效，请重试", 409, "SESSION_LEASE_LOST")

logger = structlog.get_logger(__name__)


class RunStore:
    """记录谁正在处理一个会话，以及如何通知该请求停止并等待收尾。"""

    def __init__(
        self,
        redis: Redis | None,
        ttl_seconds: int = 3600,
        health_timeout_seconds: float = 2.0,
        cancel_channel: str = "edunexus:ai-agent:run-cancel",
    ) -> None:
        """初始化运行状态存储及跨实例取消依赖。"""
        self.redis = redis
        self.ttl_seconds = ttl_seconds
        self.health_timeout_seconds = health_timeout_seconds
        self.cancel_channel = cancel_channel
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._finished_events: dict[str, asyncio.Event] = {}
        self._session_requests: dict[str, str] = {}
        self._pubsub: Any | None = None
        self._listener_task: asyncio.Task[None] | None = None
        self._closed = False
        self._renewals: dict[str, asyncio.Task] = {}
        self._lost: set[str] = set()

    @property
    def redis_enabled(self) -> bool:
        """返回当前运行状态存储是否配置了 Redis。"""
        return self.redis is not None

    async def open(self) -> None:
        """验证 Redis 连接并订阅跨实例取消频道。"""
        if self.redis is None:
            return
        if not await self.ready():
            raise RuntimeError("Redis 连接失败，无法初始化运行状态存储")
        self._closed = False
        await self._subscribe()
        self._listener_task = asyncio.create_task(
            self._listen_for_cancellations(), name="redis-run-cancellation-listener"
        )

    async def ready(self) -> bool:
        """在限定时间内探测 Redis 是否可用。"""
        if self.redis is None:
            return True
        try:
            return bool(
                await asyncio.wait_for(
                    self.redis.ping(), timeout=self.health_timeout_seconds
                )
            )
        except (TimeoutError, RedisError, OSError):
            return False

    async def start(self, session_id: str, request_id: str) -> asyncio.Event:
        """先取得会话执行权，再登记取消信号，返回当前请求的取消事件。"""
        if session_id in self._session_requests:
            raise SessionBusyError()
        if self.redis:
            # NX 表示不存在才写入，确保同一会话只有一个持有者；过期时间需要定期续租。
            acquired = await self.redis.set(
                f"edunexus:ai-agent:session-run:{session_id}", request_id,
                nx=True, ex=self.ttl_seconds,
            )
            if not acquired:
                raise SessionBusyError()
            try:
                await self.redis.set(f"edunexus:ai-agent:running:{request_id}",
                                     session_id, ex=self.ttl_seconds)
            except BaseException:
                await self.finish(session_id, request_id)
                raise
        event = asyncio.Event()
        self._cancel_events[request_id] = event
        self._finished_events[request_id] = asyncio.Event()
        self._session_requests[session_id] = request_id
        if self.redis:
            self._renewals[request_id] = asyncio.create_task(self._renew(session_id, request_id))
        return event

    async def assert_owner(self, session_id: str, request_id: str) -> None:
        """确认执行权仍属于当前 request_id，失效时触发取消并抛异常。"""
        valid = self._session_requests.get(session_id) == request_id and request_id not in self._lost
        if valid and self.redis:
            try:
                owner = await self.redis.get(f"edunexus:ai-agent:session-run:{session_id}")
                if isinstance(owner, bytes):
                    owner = owner.decode()
                valid = owner == request_id
            except (RedisError, OSError):
                valid = False
        if not valid:
            self._lost.add(request_id)
            event = self._cancel_events.get(request_id)
            if event:
                event.set()
            raise LeaseLostError()

    async def _renew(self, session_id: str, request_id: str) -> None:
        """定时给自己的租约续期；长摘要处理中也要保持执行权，失败则通知请求取消。"""
        try:
            while True:
                await asyncio.sleep(max(0.1, self.ttl_seconds / 3))
                renewed = await self.redis.eval(
                    "if redis.call('get', KEYS[1]) == ARGV[1] then "
                    "redis.call('expire', KEYS[1], ARGV[2]); "
                    "redis.call('expire', KEYS[2], ARGV[2]); return 1 else return 0 end",
                    2, f"edunexus:ai-agent:session-run:{session_id}",
                    f"edunexus:ai-agent:running:{request_id}", request_id, self.ttl_seconds,
                )
                if not renewed:
                    raise LeaseLostError()
        except asyncio.CancelledError:
            raise
        except Exception:
            self._lost.add(request_id)
            event = self._cancel_events.get(request_id)
            if event:
                event.set()
            logger.warning("session_lease_lost", request_id=request_id)

    async def stop(self, session_id: str, request_id: str | None = None) -> bool:
        """设置取消标记并通过 Redis 通知运行请求所在的实例。"""
        if request_id is None:
            request_id = self._session_requests.get(session_id)
        if request_id is None and self.redis:
            request_id = await self.redis.get(f"edunexus:ai-agent:session-run:{session_id}")
        if request_id is None:
            return False
        if isinstance(request_id, bytes):
            request_id = request_id.decode("utf-8")
        event = self._cancel_events.get(request_id)
        if event:
            event.set()
        if self.redis:
            async with self.redis.pipeline(transaction=False) as pipeline:
                pipeline.set(
                    f"edunexus:ai-agent:cancel:{request_id}", "1", ex=self.ttl_seconds
                )
                pipeline.publish(self.cancel_channel, request_id)
                await pipeline.execute()
        return True

    async def stop_and_wait(
        self,
        session_id: str,
        request_id: str | None = None,
        timeout_seconds: float = 5.0,
    ) -> bool:
        """通知请求取消，并在限时内等待最终保存完成；等待超时会记录日志。"""
        if request_id is None:
            request_id = self._session_requests.get(session_id)
        if request_id is None and self.redis:
            request_id = await self.redis.get(f"edunexus:ai-agent:session-run:{session_id}")
        if request_id is None:
            return False
        if isinstance(request_id, bytes):
            request_id = request_id.decode("utf-8")

        finished_event = self._finished_events.get(request_id)
        if not await self.stop(session_id, request_id):
            return False

        try:
            if finished_event is not None:
                await asyncio.wait_for(finished_event.wait(), timeout=timeout_seconds)
            elif self.redis:
                await asyncio.wait_for(
                    self._wait_until_not_running(request_id), timeout=timeout_seconds
                )
        except TimeoutError:
            logger.warning(
                "run_cancellation_persistence_timeout",
                session_id=session_id,
                request_id=request_id,
            )
        return True

    async def is_cancelled(self, request_id: str, event: asyncio.Event) -> bool:
        """同时检查本地事件和 Redis 取消标记。"""
        if event.is_set():
            return True
        if self.redis:
            return bool(await self.redis.exists(f"edunexus:ai-agent:cancel:{request_id}"))
        return False

    async def finish(self, session_id: str, request_id: str) -> None:
        """清理已结束请求，且不删除同一会话较新的运行映射。"""
        renewal = self._renewals.pop(request_id, None)
        if renewal:
            renewal.cancel()
            with suppress(asyncio.CancelledError):
                await renewal
        self._lost.discard(request_id)
        self._cancel_events.pop(request_id, None)
        if self._session_requests.get(session_id) == request_id:
            self._session_requests.pop(session_id, None)
        finished = self._finished_events.pop(request_id, None)
        try:
            if self.redis:
                # 单次原子清理，旧请求不能删除继任者的会话锁。
                await self.redis.eval(
                    "if redis.call('get', KEYS[1]) == ARGV[1] then "
                    "redis.call('del', KEYS[1]) end; "
                    "return redis.call('del', KEYS[2], KEYS[3])",
                    3,
                    f"edunexus:ai-agent:session-run:{session_id}",
                    f"edunexus:ai-agent:running:{request_id}",
                    f"edunexus:ai-agent:cancel:{request_id}",
                    request_id,
                )
        except (RedisError, OSError) as exc:
            # 剩余键由 TTL 回收，清理故障不能把已提交的成功结果改写成失败。
            logger.warning("run_cleanup_failed", request_id=request_id, error=type(exc).__name__)
        finally:
            if finished:
                finished.set()

    async def close(self) -> None:
        """停止订阅任务并关闭 Redis 连接。"""
        self._closed = True
        for session_id, request_id in list(self._session_requests.items()):
            with suppress(Exception):
                await self.finish(session_id, request_id)
        if self._listener_task:
            self._listener_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._listener_task
            self._listener_task = None
        await self._close_pubsub()
        if self.redis:
            await self.redis.aclose()
        self._cancel_events.clear()
        for event in self._finished_events.values():
            event.set()
        self._finished_events.clear()
        self._session_requests.clear()

    async def _wait_until_not_running(self, request_id: str) -> None:
        """当前实例没有本地完成事件时，等待 Redis 中目标请求的运行标记消失。"""
        while self.redis and await self.redis.exists(f"edunexus:ai-agent:running:{request_id}"):
            await asyncio.sleep(0.05)

    async def _subscribe(self) -> None:
        """订阅跨实例取消频道，使其他实例也能通知本机正在执行的摘要/回答停止。"""
        if self.redis is None:
            return
        self._pubsub = self.redis.pubsub()
        await self._pubsub.subscribe(self.cancel_channel)

    async def _listen_for_cancellations(self) -> None:
        """监听共享频道并唤醒当前实例中的目标运行任务。"""
        while not self._closed:
            try:
                message = await self._pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=1.0
                )
                if not message:
                    continue
                request_id = message.get("data")
                if isinstance(request_id, bytes):
                    request_id = request_id.decode("utf-8")
                event = self._cancel_events.get(str(request_id))
                if event:
                    event.set()
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError, AttributeError):
                logger.exception("redis_cancel_subscription_failed")
                await self._reconnect_subscription()

    async def _reconnect_subscription(self) -> None:
        """订阅异常后关闭旧连接，持续重试订阅，直到成功或服务关闭。"""
        await self._close_pubsub()
        while not self._closed:
            await asyncio.sleep(1)
            try:
                await self._subscribe()
                return
            except (RedisError, OSError):
                logger.exception("redis_cancel_subscription_reconnect_failed")

    async def _close_pubsub(self) -> None:
        """取消订阅并关闭订阅连接，兼容连接已经断开的清理场景。"""
        if self._pubsub is None:
            return
        with suppress(Exception):
            await self._pubsub.unsubscribe(self.cancel_channel)
        with suppress(Exception):
            await self._pubsub.aclose()
        self._pubsub = None
