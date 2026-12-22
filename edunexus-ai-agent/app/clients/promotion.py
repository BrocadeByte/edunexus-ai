from typing import Any

from app.clients.base import ServiceClient


class PromotionClient(ServiceClient):
    """访问促销服务中与当前用户关联的优惠券接口。"""

    async def unused_coupons(
        self, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """按 Java UserCouponQuery 契约查询当前用户未使用优惠券。"""
        return await self.get(
            "/user-coupons/page",
            user_id=user_id,
            request_id=request_id,
            params={"pageNo": page_no, "pageSize": page_size, "status": 1},
        )
