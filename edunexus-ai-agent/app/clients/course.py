from typing import Any

from app.clients.base import ServiceClient


class CourseClient(ServiceClient):
    """访问课程服务的课程基础信息和完整详情接口。"""

    async def base_info(self, course_id: int, user_id: int, request_id: str) -> dict[str, Any]:
        """调用内部业务服务并返回解析后的结果。"""
        return await self.get(
            f"/courses/baseInfo/{course_id}",
            user_id=user_id,
            request_id=request_id,
            params={"see": True},
        )

    async def full_info(self, course_id: int, user_id: int, request_id: str) -> dict[str, Any]:
        """调用内部业务服务并返回解析后的结果。"""
        return await self.get(
            f"/course/{course_id}",
            user_id=user_id,
            request_id=request_id,
            params={"withCatalogue": True, "withTeachers": True},
        )
