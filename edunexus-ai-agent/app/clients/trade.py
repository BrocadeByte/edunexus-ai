from typing import Any

from app.clients.base import ServiceClient


class TradeClient(ServiceClient):
    """访问交易服务的订单预览、查询和确定性下单接口。"""

    async def pending_orders(
        self, page_no: int, page_size: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """按 Java OrderPageQuery 契约查询当前用户待支付订单。"""
        return await self.get(
            "/orders/page",
            user_id=user_id,
            request_id=request_id,
            params={"pageNo": page_no, "pageSize": page_size, "status": 1},
        )

    async def pre_place_order(
        self, course_ids: list[int], user_id: int, request_id: str
    ) -> dict[str, Any]:
        """生成价格和优惠预览，不向订单表写入数据。"""
        return await self.get(
            "/orders/prePlaceOrder",
            user_id=user_id,
            request_id=request_id,
            params={"courseIds": course_ids},
        )

    async def query_order(
        self, order_id: int, user_id: int, request_id: str
    ) -> dict[str, Any]:
        """按订单 ID 查询当前用户订单，用于超时后的结果确认。"""
        return await self.get(
            f"/orders/{order_id}", user_id=user_id, request_id=request_id
        )

    async def place_order(
        self,
        course_ids: list[int],
        coupon_ids: list[int],
        order_id: int,
        user_id: int,
        request_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """使用稳定幂等键为当前用户创建订单。"""
        return await self.post(
            "/orders/placeOrder",
            user_id=user_id,
            request_id=request_id,
            idempotency_key=idempotency_key,
            json={"courseIds": course_ids, "couponIds": coupon_ids, "orderId": order_id},
        )