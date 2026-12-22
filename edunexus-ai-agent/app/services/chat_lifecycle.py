"""对话执行期间复用一个停止监听任务，空闲时也能发现丢失的跨实例通知。"""

import asyncio
from contextlib import suppress

from app.memory.budget import request_usage


class StopRequested(asyncio.CancelledError):
    """请求内主动停止，与外部取消消费协程分开处理。"""


class RunGuard:
    def __init__(self, store, session_id, usage, event, poll_seconds=1.0):
        self.store, self.session_id, self.usage = store, session_id, usage
        self.event = event
        self.poll_seconds = poll_seconds
        # 本地停止信号独立于 Redis 轮询，即使 Redis 读取阻塞也能及时中断模型。
        self.watchers = {asyncio.create_task(event.wait())}
        if store.redis_enabled:
            self.watchers.add(asyncio.create_task(self._poll()))

    async def owner(self):
        self.usage.metrics.redis_checks += int(self.store.redis_enabled)
        await self.store.assert_owner(self.session_id, self.usage.request_id)

    async def active(self):
        """在模型、工具等调用边界强校验，不随输出片段数增加。"""
        await self.owner()
        if await self.cancelled():
            self.event.set()
            raise asyncio.CancelledError()

    async def cancelled(self):
        if self.event.is_set():
            return True
        self.usage.metrics.redis_checks += int(self.store.redis_enabled)
        return await self.store.is_cancelled(self.usage.request_id, self.event)

    async def _poll(self):
        while not self.event.is_set():
            await asyncio.sleep(self.poll_seconds)
            await self.owner()
            if await self.cancelled():
                self.event.set()

    async def wait(self, operation):
        """隔离请求上下文，任何出口都等待在途操作退出后再复用数据库会话。"""
        token = request_usage.set(self.usage)
        try:
            task = asyncio.ensure_future(operation)
        finally:
            request_usage.reset(token)
        try:
            done, _ = await asyncio.wait(
                self.watchers | {task}, return_when=asyncio.FIRST_COMPLETED
            )
            for watcher in done & self.watchers:
                watcher.result()  # 将租约丢失或 Redis 故障传递给流式处理器。
            if self.event.is_set() or task.cancelled():
                raise StopRequested()
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                with suppress(Exception, asyncio.CancelledError):
                    await task
            elif not task.cancelled():
                task.exception()  # 停止事件与图异常同时就绪时也要回收异常。

    async def close(self):
        for watcher in self.watchers:
            watcher.cancel()
        await asyncio.gather(*self.watchers, return_exceptions=True)
