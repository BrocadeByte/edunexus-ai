import asyncio
from datetime import datetime, timedelta

import httpx
import pytest
import respx

from app.clients.promotion import PromotionClient
from app.clients.trade import TradeClient
from app.services.action_items import (
    build_action_items,
    build_expiring_coupons,
    render_action_items_markdown,
    render_expiring_coupons_markdown,
    render_pending_orders_markdown,
)
from app.tools.business import BusinessTools
from app.tools.factory import build_tool_registry
from app.tools.governance import ToolArgumentsError, ToolContext, ToolExecutor


# 验证订单与优惠券客户端的分页、状态和身份请求头符合 Java 接口约定。
async def test_order_and_coupon_clients_match_java_query_dtos() -> None:
    with (
        respx.mock(base_url="http://trade-service") as trade_router,
        respx.mock(base_url="http://promotion-service") as promotion_router,
    ):
        orders = trade_router.get("/orders/page").mock(
            return_value=httpx.Response(
                200, json={"code": 200, "data": {"total": 0, "pages": 0, "list": []}}
            )
        )
        coupons = promotion_router.get("/user-coupons/page").mock(
            return_value=httpx.Response(
                200, json={"code": 200, "data": {"total": 0, "pages": 0, "list": []}}
            )
        )
        trade = TradeClient("http://trade-service", 1)
        promotion = PromotionClient("http://promotion-service", 1)
        try:
            await trade.pending_orders(1, 20, 42, "action-request")
            await promotion.unused_coupons(1, 50, 42, "action-request")
        finally:
            await trade.close()
            await promotion.close()

    assert dict(orders.calls[0].request.url.params) == {
        "pageNo": "1",
        "pageSize": "20",
        "status": "1",
    }
    assert dict(coupons.calls[0].request.url.params) == {
        "pageNo": "1",
        "pageSize": "50",
        "status": "1",
    }
    for route in (orders, coupons):
        request = route.calls[0].request
        assert request.headers["user-info"] == "42"
        assert request.headers["x-request-id"] == "action-request"


# 验证待办按实体去重、按优先级限量展示，并保留各条建议的数据来源。
def test_action_items_are_deduplicated_limited_and_traceable() -> None:
    now = datetime(2026, 8, 1, 12, 0, 0)
    sources = {
        "lessons": {
            "list": [
                {
                    "id": 101,
                    "courseId": 7,
                    "courseName": "Java 并发",
                    "status": 1,
                    "expireTime": (now + timedelta(days=2)).isoformat(),
                }
            ]
        },
        "currentLesson": {
            "courseId": 7,
            "courseName": "Java 并发",
            "latestSectionName": "线程池",
            "latestSectionIndex": 9,
        },
        "learningPlans": {
            "list": [
                {
                    "courseId": 7,
                    "courseName": "Java 并发",
                    "weekFreq": 7,
                    "weekLearnedSections": 0,
                }
            ]
        },
        "pendingOrders": {
            "list": [
                {
                    "id": 201,
                    "status": 1,
                    "statusDesc": "待支付",
                    "realAmount": 9900,
                    "details": [{"courseName": "Redis 实战"}],
                },
                {"id": 201, "status": 1, "details": []},
            ]
        },
        "unusedCoupons": {
            "list": [
                {
                    "id": 301,
                    "name": "满 100 减 20",
                    "termEndTime": (now + timedelta(days=1)).isoformat(),
                    "thresholdAmount": 10000,
                    "discountValue": 2000,
                },
                {
                    "id": 301,
                    "name": "满 100 减 20",
                    "termEndTime": (now + timedelta(days=1)).isoformat(),
                },
            ]
        },
        "todayPoints": [{"type": "课程学习", "points": 10, "maxPoints": 50}],
    }

    result = build_action_items(sources, [], max_items=3, now=now)

    assert result["status"] == "ok"
    assert result["summary"] == {
        "candidateCount": 4,
        "returnedCount": 3,
        "unavailableSourceCount": 0,
    }
    assert [item["id"] for item in result["items"]] == [
        "course:7",
        "coupon:301",
        "order:201",
    ]
    course = result["items"][0]
    assert "2 天后到期" in course["reason"]
    assert "本周计划进度落后" in course["reason"]
    assert course["action"]["courseId"] == 7
    assert {source["source"] for source in course["sources"]} == {
        "lessons",
        "currentLesson",
        "learningPlans",
    }
    assert all(source["tool"] == "query_my_action_items" for source in course["sources"])
    order = result["items"][2]
    assert order["action"]["instruction"] == (
        "前往个人中心 > 我的订单处理（订单 ID：201）"
    )
    assert "url" not in order["action"]
    assert "markdownLink" not in order["action"]
    assert all(source["data"] for item in result["items"] for source in item["sources"])
    assert all(
        item["action"].get("instruction")
        for item in result["items"]
    )


# 验证待办中的订单操作使用带订单标识的文字说明，不生成未经约定的链接。
def test_action_items_markdown_uses_plain_order_instruction() -> None:
    result = build_action_items(
        {
            "pendingOrders": {
                "list": [{"id": "1899736063706468354", "status": 1, "details": []}]
            }
        },
        [],
    )

    markdown = render_action_items_markdown(result)

    assert "行动：前往个人中心 > 我的订单处理" in markdown
    assert "订单 ID：1899736063706468354" in markdown
    assert "[查看订单]" not in markdown
    assert "myOrderDetails" not in markdown
    assert "http" not in markdown


# 验证没有待办时返回明确的空状态及一致的展示文案。
def test_action_items_return_understandable_empty_state() -> None:
    result = build_action_items(
        {
            "lessons": {"list": []},
            "currentLesson": None,
            "learningPlans": {"list": []},
            "pendingOrders": {"list": []},
            "unusedCoupons": {"list": []},
            "todayPoints": [],
        },
        [],
    )

    assert result["status"] == "empty"
    assert result["message"] == "当前没有需要优先处理的待办"
    assert result["items"] == []
    assert result["summary"]["candidateCount"] == 0
    assert result["unavailableSources"] == []
    assert render_action_items_markdown(result) == "当前没有需要优先处理的待办"


# 验证订单与优惠券快捷回答正确展示金额、到期天数及现有页面入口。
def test_order_and_coupon_shortcut_renderers_use_existing_page_paths() -> None:
    orders = render_pending_orders_markdown(
        {
            "list": [
                {
                    "id": "2087557566371577857",
                    "status": 1,
                    "realAmount": 1,
                    "details": [{"courseName": "Java 入门"}],
                }
            ]
        }
    )
    coupons = build_expiring_coupons(
        {
            "list": [
                {
                    "id": 9,
                    "name": "满 100 减 20",
                    "termEndTime": "2026-08-15T00:00:00",
                }
            ]
        },
        now=datetime(2026, 8, 13, 12, 0, 0),
    )
    coupon_text = render_expiring_coupons_markdown(coupons)

    assert "待支付：¥0.01" in orders
    assert "个人中心 > 我的订单" in orders
    assert "2 天后到期" in coupon_text
    assert "个人中心 > 我的优惠券" in coupon_text


class ConcurrentLearningClient:
    # 保存共享的调用启动记录和放行事件，用于验证学习查询并发执行。
    def __init__(self, started: set[str], release: asyncio.Event) -> None:
        self.started = started
        self.release = release

    # 记录数据源已启动，等待统一放行后返回预设结果。
    async def _result(self, name, value):
        self.started.add(name)
        await self.release.wait()
        return value

    # 校验课表查询参数，并通过共享事件返回模拟课表数据。
    async def my_lessons(self, page_no, page_size, user_id, request_id):
        assert (page_no, page_size, user_id, request_id) == (1, 50, 42, "request-1")
        return await self._result("lessons", {"list": []})

    # 校验用户和请求标识，并模拟无最近学习课程的结果。
    async def current_lesson(self, user_id, request_id):
        assert (user_id, request_id) == (42, "request-1")
        return await self._result("current", None)

    # 校验学习计划的分页及身份参数，并等待统一放行。
    async def learning_plans(self, page_no, page_size, user_id, request_id):
        assert (page_no, page_size, user_id, request_id) == (1, 50, 42, "request-1")
        return await self._result("plans", {"list": []})

    # 等待统一放行后模拟积分接口超时，以检验单数据源失败的处理。
    async def today_points(self, user_id, request_id):
        assert (user_id, request_id) == (42, "request-1")
        self.started.add("points")
        await self.release.wait()
        raise httpx.ReadTimeout("learning timeout")


class ConcurrentTradeClient:
    # 保存用于协调订单查询并发测试的启动集合和放行事件。
    def __init__(self, started: set[str], release: asyncio.Event) -> None:
        self.started = started
        self.release = release

    # 校验订单查询参数，等待统一放行后返回一笔待支付订单。
    async def pending_orders(self, page_no, page_size, user_id, request_id):
        assert (page_no, page_size, user_id, request_id) == (1, 20, 42, "request-1")
        self.started.add("orders")
        await self.release.wait()
        return {"list": [{"id": 9, "status": 1, "details": []}]}


class ConcurrentPromotionClient:
    # 保存用于协调优惠券查询并发测试的启动集合和放行事件。
    def __init__(self, started: set[str], release: asyncio.Event) -> None:
        self.started = started
        self.release = release

    # 校验优惠券查询参数，等待统一放行后返回空列表。
    async def unused_coupons(self, page_no, page_size, user_id, request_id):
        assert (page_no, page_size, user_id, request_id) == (1, 50, 42, "request-1")
        self.started.add("coupons")
        await self.release.wait()
        return {"list": []}


# 验证六个数据源并发启动，单个来源超时后仍保留成功结果并标记部分失败。
async def test_aggregation_is_concurrent_and_keeps_results_when_one_source_fails() -> None:
    started: set[str] = set()
    release = asyncio.Event()
    tools = BusinessTools(
        None,
        None,
        ConcurrentTradeClient(started, release),
        ConcurrentLearningClient(started, release),
        ConcurrentPromotionClient(started, release),
    )

    task = asyncio.create_task(tools.query_my_action_items(5, 42, "request-1"))
    for _ in range(20):
        if len(started) == 6:
            break
        await asyncio.sleep(0)
    assert started == {"lessons", "current", "plans", "points", "orders", "coupons"}
    release.set()
    result = await task

    assert result["status"] == "partial"
    assert [item["id"] for item in result["items"]] == ["order:9"]
    assert result["unavailableSources"] == [
        {
            "source": "todayPoints",
            "tool": "query_my_action_items",
            "endpoint": "GET /points/today",
            "errorType": "ReadTimeout",
        }
    ]


class ActionItemTools:
    # 初始化待办工具替身的调用记录。
    def __init__(self) -> None:
        self.calls = []

    # 记录条数上限和服务端身份，并返回模拟空待办结果。
    async def query_my_action_items(self, max_items, user_id, request_id):
        self.calls.append((max_items, user_id, request_id))
        return {"status": "empty", "items": []}


# 验证待办工具注入用户身份，并拒绝模型覆盖不允许的查询参数。
async def test_action_item_tool_injects_user_and_rejects_query_overrides() -> None:
    tools = ActionItemTools()
    executor = ToolExecutor(build_tool_registry(tools), session_factory=None)
    context = ToolContext("request-2", "session-2", 42, "consult")

    result = await executor.execute("query_my_action_items", {"maxItems": 3}, context)

    assert result == {"status": "empty", "items": []}
    assert tools.calls == [(3, 42, "request-2")]
    with pytest.raises(ToolArgumentsError):
        await executor.execute(
            "query_my_action_items",
            {"maxItems": 5, "userId": 99, "status": 2, "sortBy": "user_id"},
            context,
        )


# 验证今日待办问题命中稳定的快捷意图及规则标识。
def test_action_item_question_routes_to_consult_agent() -> None:
    from app.graph.builder import match_shortcut

    result = match_shortcut("今天我该做什么？")

    assert result is not None
    assert result.intent == "action_items"
    assert result.rule_id == "shortcut.action_items.v1"


# 验证订单与优惠券快捷回答均最多展示前五项。
def test_order_and_coupon_shortcut_renderers_limit_visible_items_to_five() -> None:
    orders = render_pending_orders_markdown(
        {
            "list": [
                {"id": index, "status": 1, "details": []}
                for index in range(1, 7)
            ]
        }
    )
    coupons = render_expiring_coupons_markdown(
        {
            "items": [
                {
                    "couponId": index,
                    "name": f"优惠券 {index}",
                    "daysUntilExpiry": index,
                }
                for index in range(1, 7)
            ]
        }
    )

    assert "以下展示前 5 笔" in orders
    assert "订单 6" not in orders
    assert "以下展示前 5 张" in coupons
    assert "优惠券 6" not in coupons


# 验证订单标识无效时不会生成可操作的待办条目。
def test_pending_order_rejects_invalid_route_id() -> None:
    result = build_action_items(
        {
            "pendingOrders": {
                "list": [{"id": "undefined", "status": 1, "details": []}]
            }
        },
        [],
    )

    assert result["status"] == "empty"
    assert result["items"] == []
