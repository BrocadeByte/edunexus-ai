import asyncio
import pytest
from collections import defaultdict
from types import SimpleNamespace

from redis.exceptions import ConnectionError

from app.api.health import ready
from app.memory.run_store import RunStore, SessionBusyError, LeaseLostError


class FakeRedisBackend:
    # 初始化共享的模拟 Redis 数据、过期配置和订阅队列集合。
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)


class FakePipeline:
    # 保存模拟客户端并初始化待执行的批量操作。
    def __init__(self, client) -> None:
        self.client = client
        self.operations = []

    # 进入异步上下文时返回当前模拟管道。
    async def __aenter__(self):
        return self

    # 退出模拟管道上下文，不吞掉内部异常。
    async def __aexit__(self, exc_type, exc, traceback):
        return None

    # 将写键操作和过期时间加入队列，并支持链式调用。
    def set(self, key, value, ex=None):
        self.operations.append(("set", key, value, ex))
        return self

    # 将频道发布操作加入队列，并支持链式调用。
    def publish(self, channel, value):
        self.operations.append(("publish", channel, value))
        return self

    # 按入队顺序执行模拟写键和发布操作，返回各次执行结果。
    async def execute(self):
        results = []
        for operation in self.operations:
            if operation[0] == "set":
                _, key, value, ttl = operation
                results.append(await self.client.set(key, value, ex=ttl))
            else:
                _, channel, value = operation
                results.append(await self.client.publish(channel, value))
        return results


class FakePubSub:
    # 保存共享后端，并创建接收消息的队列和订阅频道集合。
    def __init__(self, backend: FakeRedisBackend) -> None:
        self.backend = backend
        self.queue: asyncio.Queue = asyncio.Queue()
        self.channels: set[str] = set()

    # 登记频道订阅，将当前消息队列加入共享订阅者集合。
    async def subscribe(self, channel: str) -> None:
        self.channels.add(channel)
        self.backend.subscribers[channel].add(self.queue)

    # 移除频道订阅，并将当前队列从共享订阅者集合中删除。
    async def unsubscribe(self, channel: str) -> None:
        self.channels.discard(channel)
        self.backend.subscribers[channel].discard(self.queue)

    # 在指定超时内等待一条发布消息，超时则返回空值。
    async def get_message(self, ignore_subscribe_messages=True, timeout=0):
        del ignore_subscribe_messages
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except TimeoutError:
            return None

    # 关闭模拟订阅客户端前取消全部已登记频道。
    async def aclose(self) -> None:
        for channel in tuple(self.channels):
            await self.unsubscribe(channel)


class FakeRedis:
    # 保存共享后端和可用性开关，并初始化连接关闭状态。
    def __init__(self, backend: FakeRedisBackend, available: bool = True) -> None:
        self.backend = backend
        self.available = available
        self.closed = False

    # 模拟 Redis 连通性检查，不可用时抛出连接错误。
    async def ping(self):
        if not self.available:
            raise ConnectionError("redis unavailable")
        return True

    # 校验调用未启用事务模式，并创建模拟批量操作管道。
    def pipeline(self, transaction=False):
        assert transaction is False
        return FakePipeline(self)

    # 模拟键写入、仅不存在时写入及过期参数记录。
    async def set(self, key, value, ex=None, nx=False):
        if nx and key in self.backend.data:
            return False
        self.backend.data[key] = value
        if ex is not None:
            self.backend.ttls[key] = ex
        return True

    # 读取共享后端中的模拟键值。
    async def get(self, key):
        return self.backend.data.get(key)

    # 以整数结果返回模拟键是否存在。
    async def exists(self, key):
        return int(key in self.backend.data)

    # 删除指定模拟键及其过期配置，并返回实际删除数量。
    async def delete(self, *keys):
        removed = 0
        for key in keys:
            removed += int(key in self.backend.data)
            self.backend.data.pop(key, None)
            self.backend.ttls.pop(key, None)
        return removed

    # 模拟租约脚本的所有者比较，以及匹配后的续期或删除操作。
    async def eval(self, script, key_count, *args):
        assert "redis.call('get'" in script
        key = args[0]
        expected = args[key_count]
        if key_count == 3:
            await self.delete(args[1], args[2])
        if self.backend.data.get(key) != expected:
            return 0
        if key_count == 2:
            self.backend.ttls[key] = args[-1]
            self.backend.ttls[args[1]] = args[-1]
            return 1
        return await self.delete(key)

    # 向所有已订阅队列投递消息，并返回订阅者数量。
    async def publish(self, channel, value):
        queues = tuple(self.backend.subscribers[channel])
        for queue in queues:
            await queue.put({"type": "message", "channel": channel, "data": value})
        return len(queues)

    # 创建连接到同一共享后端的发布订阅客户端。
    def pubsub(self):
        return FakePubSub(self.backend)

    # 将模拟 Redis 客户端标记为已关闭。
    async def aclose(self):
        self.closed = True


# 验证运行状态及过期时间被记录，并通过 Redis 发布订阅实现跨实例停止。
async def test_cross_instance_stop_uses_redis_pubsub() -> None:
    backend = FakeRedisBackend()
    first = RunStore(FakeRedis(backend), ttl_seconds=120)
    second = RunStore(FakeRedis(backend), ttl_seconds=120)
    await first.open()
    await second.open()
    try:
        event = await first.start("session-1", "request-1")

        assert backend.data["edunexus:ai-agent:running:request-1"] == "session-1"
        assert backend.data["edunexus:ai-agent:session-run:session-1"] == "request-1"
        assert backend.ttls["edunexus:ai-agent:running:request-1"] == 120
        assert await second.stop("session-1") is True

        await asyncio.wait_for(event.wait(), timeout=0.5)
        assert await first.is_cancelled("request-1", event) is True
    finally:
        await first.close()
        await second.close()


# 验证跨实例停止等待会持续到远端运行实际结束。
async def test_cross_instance_stop_and_wait_observes_remote_finish() -> None:
    backend = FakeRedisBackend()
    first = RunStore(FakeRedis(backend), ttl_seconds=120)
    second = RunStore(FakeRedis(backend), ttl_seconds=120)
    await first.open()
    await second.open()
    try:
        event = await first.start("session-1", "request-1")
        stop_task = asyncio.create_task(second.stop_and_wait("session-1"))

        await asyncio.wait_for(event.wait(), timeout=0.5)
        assert stop_task.done() is False
        await first.finish("session-1", "request-1")

        assert await asyncio.wait_for(stop_task, timeout=0.5) is True
    finally:
        await first.close()
        await second.close()


# 验证旧运行结束时不会删除已经指向新请求的会话占用记录。
async def test_finish_preserves_newer_session_request() -> None:
    backend = FakeRedisBackend()
    store = RunStore(FakeRedis(backend))
    await store.open()
    try:
        await store.start("session-1", "request-old")
        with pytest.raises(SessionBusyError):
            await store.start("session-1", "request-new")
        # Simulate lease expiry and a successor on another instance.
        backend.data["edunexus:ai-agent:session-run:session-1"] = "request-new"
        await store.finish("session-1", "request-old")

        assert backend.data["edunexus:ai-agent:session-run:session-1"] == "request-new"
    finally:
        await store.close()


# 验证本地停止等待仅在运行收尾完成后返回。
async def test_stop_and_wait_returns_only_after_run_finishes() -> None:
    store = RunStore(None)
    await store.start("session-1", "request-1")

    stop_task = asyncio.create_task(store.stop_and_wait("session-1"))
    await asyncio.sleep(0)

    assert stop_task.done() is False
    await store.finish("session-1", "request-1")
    assert await asyncio.wait_for(stop_task, timeout=0.5) is True


# 验证 Redis 不可用时就绪检查返回服务不可用及明确依赖状态。
async def test_ready_reports_unavailable_redis() -> None:
    run_store = RunStore(FakeRedis(FakeRedisBackend(), available=False))
    registry = SimpleNamespace(
        registered=True,
        settings=SimpleNamespace(nacos_enabled=True),
    )
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(nacos_registry=registry, run_store=run_store)
        )
    )

    assert await ready(request) == {
        "status": "DOWN",
        "nacos": "registered",
        "redis": "unavailable",
    }


# 验证不同实例无法同时获得同一会话，但可分别运行不同会话。
async def test_two_instances_cannot_acquire_the_same_session():
    backend = FakeRedisBackend()
    first, second = RunStore(FakeRedis(backend)), RunStore(FakeRedis(backend))
    try:
        await first.start("s", "one")
        with pytest.raises(SessionBusyError):
            await second.start("s", "two")
        await second.start("different", "three")
        assert backend.data["edunexus:ai-agent:session-run:s"] == "one"
        assert not second._cancel_events.get("two")
    finally:
        await first.close()
        await second.close()


# 验证租约自动续期，所有权丢失时取消原运行且不释放后继请求的占用。
async def test_lease_renews_and_loss_cancels_owner_without_releasing_successor():
    backend = FakeRedisBackend()
    store = RunStore(FakeRedis(backend), ttl_seconds=0.3)
    try:
        event = await store.start("s", "old")
        backend.ttls["edunexus:ai-agent:session-run:s"] = 0
        await asyncio.sleep(0.13)
        assert backend.ttls["edunexus:ai-agent:session-run:s"] == 0.3
        backend.data["edunexus:ai-agent:session-run:s"] = "new"
        await asyncio.wait_for(event.wait(), 0.4)
        with pytest.raises(LeaseLostError):
            await store.assert_owner("s", "old")
        await store.finish("s", "old")
        assert backend.data["edunexus:ai-agent:session-run:s"] == "new"
    finally:
        await store.close()


async def test_redis_cleanup_failure_releases_local_waiters(monkeypatch):
    async def fail(*args):
        raise ConnectionError("unavailable")

    store = RunStore(FakeRedis(FakeRedisBackend()))
    await store.start("session", "request")
    done = store._finished_events["request"]
    monkeypatch.setattr(store.redis, "eval", fail)
    await store.finish("session", "request")
    assert done.is_set()
    assert not store._finished_events and not store._session_requests
    assert not store._renewals and not store._cancel_events


async def test_missing_pubsub_still_interrupts_blocked_model():
    from app.memory.budget import RequestUsage
    from app.services.chat_lifecycle import RunGuard, StopRequested

    backend = FakeRedisBackend()
    store = RunStore(FakeRedis(backend))
    event = await store.start("session", "request")
    guard = RunGuard(store, "session", RequestUsage("request"), event, poll_seconds=0.01)
    backend.data["edunexus:ai-agent:cancel:request"] = "1"
    try:
        with pytest.raises(StopRequested):
            await asyncio.wait_for(guard.wait(asyncio.Event().wait()), timeout=1)
        assert event.is_set()
    finally:
        await guard.close()
        await store.finish("session", "request")
