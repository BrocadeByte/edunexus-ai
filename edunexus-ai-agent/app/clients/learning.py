from typing import Any

from app.clients.base import ServiceClient


class LearningClient(ServiceClient):
    """访问学习服务中与当前用户关联的学习进度接口。"""

    async def my_lessons(
        self, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """按 Java PageQuery 契约分页查询当前用户课表。"""
        return await self.get(
            "/lessons/page",
            user_id=user_id,
            request_id=request_id,
            params={"pageNo": page_no, "pageSize": page_size},
        )

    async def current_lesson(
        self, user_id: int, request_id: str
    ) -> dict[str, Any] | None:
        """查询当前用户最近正在学习的课程，不附加查询参数。"""
        return await self.get(
            "/lessons/now",
            user_id=user_id,
            request_id=request_id,
        )

    async def learning_plans(
        self, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """按 Java PageQuery 契约分页查询当前用户学习计划。"""
        return await self.get(
            "/lessons/plans",
            user_id=user_id,
            request_id=request_id,
            params={"pageNo": page_no, "pageSize": page_size},
        )

    async def today_points(
        self, user_id: int, request_id: str
    ) -> list[dict[str, Any]]:
        """查询当前用户今日积分来源和各来源上限。"""
        return await self.get(
            "/points/today",
            user_id=user_id,
            request_id=request_id,
        )

    async def course_progress(
        self, course_id: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """调用内部业务服务并返回解析后的结果。"""
        return await self.get(
            f"/learning-records/course/{course_id}",
            user_id=user_id,
            request_id=request_id,
        )
