import asyncio
from typing import Any

from app.clients.course import CourseClient
from app.clients.learning import LearningClient
from app.clients.promotion import PromotionClient
from app.clients.search import SearchClient
from app.clients.trade import TradeClient
from app.services.action_items import SOURCE_META as ACTION_SOURCE_META
from app.services.action_items import build_action_items, build_expiring_coupons
from app.services.learning_overview import SOURCE_META as OVERVIEW_SOURCE_META
from app.services.learning_overview import build_learning_overview


class BusinessTools:
    """聚合课程、搜索、学习和交易服务，形成模型可用的业务能力。"""

    def __init__(
        self,
        course_client: CourseClient,
        search_client: SearchClient,
        trade_client: TradeClient,
        learning_client: LearningClient,
        promotion_client: PromotionClient,
    ) -> None:
        """注入各业务服务客户端，身份参数仍由每次调用显式传入。"""
        self.course_client = course_client
        self.search_client = search_client
        self.trade_client = trade_client
        self.learning_client = learning_client
        self.promotion_client = promotion_client

    async def search_courses(
        self,
        keyword: str,
        page_no: int,
        page_size: int,
        user_id: int,
        request_id: str,
    ) -> dict[str, Any]:
        """搜索当前用户可见的课程，并透传用户和请求上下文。"""
        return await self.search_client.search_courses(
            keyword, page_no, page_size, user_id, request_id
        )

    async def query_course(
        self, course_id: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """查询指定课程的完整信息。"""
        return await self.course_client.full_info(course_id, user_id, request_id)

    async def query_learning_progress(
        self, course_id: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """查询当前用户在指定课程中的学习进度。"""
        return await self.learning_client.course_progress(course_id, user_id, request_id)

    async def query_my_lessons(
        self, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """查询当前用户的课表、学习状态和课程有效期。"""
        return await self.learning_client.my_lessons(
            page_no, page_size, user_id, request_id
        )

    async def query_current_lesson(
        self, user_id: int, request_id: str
    ) -> dict[str, Any] | None:
        """查询当前用户最近正在学习的课程。"""
        return await self.learning_client.current_lesson(user_id, request_id)

    async def query_learning_plans(
        self, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """查询当前用户本周学习计划及完成情况。"""
        return await self.learning_client.learning_plans(
            page_no, page_size, user_id, request_id
        )

    async def query_today_points(
        self, user_id: int, request_id: str
    ) -> list[dict[str, Any]]:
        """查询当前用户今日积分来源和上限。"""
        return await self.learning_client.today_points(user_id, request_id)

    async def query_learning_overview(
        self, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """并发聚合学习数据，单个来源失败时保留其余真实结果。"""
        calls = {
            "lessons": self.query_my_lessons(page_no, page_size, user_id, request_id),
            "currentLesson": self.query_current_lesson(user_id, request_id),
            "learningPlans": self.query_learning_plans(page_no, page_size, user_id, request_id),
            "todayPoints": self.query_today_points(user_id, request_id),
        }
        sources, unavailable = await _gather_sources(
            calls, "query_learning_overview", OVERVIEW_SOURCE_META
        )
        return build_learning_overview(
            sources.get("lessons"),
            sources.get("currentLesson"),
            sources.get("learningPlans"),
            sources.get("todayPoints"),
            unavailable_sources=unavailable,
        )

    async def query_my_action_items(
        self, max_items: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """并发聚合学习、订单、优惠券和积分数据，并允许单个数据源降级。"""
        calls = {
            "lessons": self.learning_client.my_lessons(1, 50, user_id, request_id),
            "currentLesson": self.learning_client.current_lesson(user_id, request_id),
            "learningPlans": self.learning_client.learning_plans(1, 50, user_id, request_id),
            "todayPoints": self.learning_client.today_points(user_id, request_id),
            "pendingOrders": self.trade_client.pending_orders(1, 20, user_id, request_id),
            "unusedCoupons": self.promotion_client.unused_coupons(1, 50, user_id, request_id),
        }
        results = await asyncio.gather(*calls.values(), return_exceptions=True)
        sources: dict[str, Any] = {}
        unavailable = []
        for name, result in zip(calls, results, strict=True):
            if isinstance(result, asyncio.CancelledError):
                raise result
            if isinstance(result, Exception):
                unavailable.append(
                    {
                        "source": name,
                        "tool": "query_my_action_items",
                        "endpoint": ACTION_SOURCE_META[name],
                        "errorType": type(result).__name__,
                    }
                )
            else:
                sources[name] = result
        return build_action_items(sources, unavailable, max_items=max_items)

    async def query_pending_orders(
        self, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """确定性查询当前用户的待支付订单。"""
        return await self.trade_client.pending_orders(1, 20, user_id, request_id)

    async def query_expiring_coupons(
        self, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """确定性查询当前用户七天内到期的未使用优惠券。"""
        coupons = await self.promotion_client.unused_coupons(
            1, 50, user_id, request_id
        )
        return build_expiring_coupons(coupons)

    async def pre_place_order(
        self, course_ids: list[int], user_id: int, request_id: str
    ) -> dict[str, Any]:
        """生成订单预览，不执行最终订单写入。"""
        return await self.trade_client.pre_place_order(course_ids, user_id, request_id)


# 并发读取各数据源，保留成功结果并汇总不可用来源，同时继续传播取消信号。
async def _gather_sources(
    calls: dict[str, Any], tool_name: str, source_meta: dict[str, str]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    results = await asyncio.gather(*calls.values(), return_exceptions=True)
    sources: dict[str, Any] = {}
    unavailable = []
    for name, result in zip(calls, results, strict=True):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, Exception):
            unavailable.append(
                {
                    "source": name,
                    "tool": tool_name,
                    "endpoint": source_meta[name],
                    "errorType": type(result).__name__,
                }
            )
        else:
            sources[name] = result
    return sources, unavailable
