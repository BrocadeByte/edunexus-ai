from typing import Any

from app.clients.base import ServiceClient


class SearchClient(ServiceClient):
    """访问搜索服务的用户侧课程检索接口。"""

    async def search_courses(
        self, keyword: str, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """按关键词分页查询当前用户可见的已上架课程。"""
        return await self.get(
            "/courses/portal",
            user_id=user_id,
            request_id=request_id,
            params={"keyword": keyword, "pageNo": page_no, "pageSize": page_size},
        )