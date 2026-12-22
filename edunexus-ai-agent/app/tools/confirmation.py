import asyncio
import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.trade import TradeClient
from app.core.errors import AiAgentError, ForbiddenError, NotFoundError
from app.db.models import ToolCallRecord, ToolConfirmation
from app.tools.governance import stable_hash


class ToolConfirmationService:
    """管理写工具的一次性确认令牌、幂等状态和确定性执行。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        trade_client: TradeClient,
        ttl_seconds: int,
    ) -> None:
        """注入确认记录存储、交易客户端和令牌有效期。"""
        self.session_factory = session_factory
        self.trade_client = trade_client
        self.ttl_seconds = ttl_seconds
        self._token_secret = secrets.token_bytes(32)
        self._creation_locks: dict[str, asyncio.Lock] = {}

    async def create_place_order_confirmation(
        self,
        request_id: str,
        session_id: str,
        user_id: int,
        course_ids: list[int],
        preview: dict[str, Any],
    ) -> dict[str, Any]:
        """根据预下单结果生成绑定用户、会话和参数的一次性确认令牌。"""
        raw_order_id = preview.get("orderId")
        if isinstance(raw_order_id, int) and not isinstance(raw_order_id, bool):
            order_id = raw_order_id
        elif isinstance(raw_order_id, str) and raw_order_id.isdigit():
            order_id = int(raw_order_id)
        else:
            raise ValueError("预下单结果缺少有效订单号")
        if order_id <= 0:
            raise ValueError("预下单结果缺少有效订单号")
        normalized_course_ids = sorted({int(value) for value in course_ids})
        if not normalized_course_ids or any(value <= 0 for value in normalized_course_ids):
            raise ValueError("预下单课程 ID 无效")
        business_hash = stable_hash(
            {
                "requestId": request_id,
                "userId": user_id,
                "courseIds": normalized_course_ids,
            }
        )
        idempotency_key = f"edunexus:place-order:{business_hash}"
        lock = self._creation_locks.setdefault(idempotency_key, asyncio.Lock())
        async with lock:
            return await self._create_or_reuse_confirmation(
                idempotency_key=idempotency_key,
                request_id=request_id,
                session_id=session_id,
                user_id=user_id,
                course_ids=normalized_course_ids,
                order_id=order_id,
                preview=preview,
            )

    # 按幂等键查询并复用有效确认记录，必要时创建或刷新记录并提交数据库。
    async def _create_or_reuse_confirmation(
        self,
        *,
        idempotency_key: str,
        request_id: str,
        session_id: str,
        user_id: int,
        course_ids: list[int],
        order_id: int,
        preview: dict[str, Any],
    ) -> dict[str, Any]:
        confirmation_id = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:32]
        token = self._deterministic_token(idempotency_key)
        arguments = {"courseIds": course_ids, "couponIds": [], "orderId": order_id}
        now = datetime.now()
        expires_at = now + timedelta(seconds=self.ttl_seconds)
        async with self.session_factory() as db:
            entity = await db.scalar(
                select(ToolConfirmation)
                .where(ToolConfirmation.idempotency_key == idempotency_key)
                .with_for_update()
            )
            reusable = entity is not None and (
                entity.status == "SUCCEEDED" or entity.expires_at > now
            )
            if reusable:
                assert entity is not None
                if not secrets.compare_digest(entity.token_hash, self._token_hash(token)):
                    raise AiAgentError(
                        "相同预览确认已存在，请重新发起本次请求",
                        409,
                        "CONFIRMATION_ALREADY_EXISTS",
                    )
                return self._confirmation_payload(entity, token)

            if entity is None:
                entity = ToolConfirmation(
                    confirmation_id=confirmation_id,
                    idempotency_key=idempotency_key,
                    request_id=request_id,
                    session_id=session_id,
                    user_id=user_id,
                    tool_name="place_order",
                    token_hash=self._token_hash(token),
                    arguments=arguments,
                    arguments_hash=stable_hash(arguments),
                    preview=preview,
                    status="PENDING",
                    expires_at=expires_at,
                )
                db.add(entity)
            else:
                entity.session_id = session_id
                entity.token_hash = self._token_hash(token)
                entity.arguments = arguments
                entity.arguments_hash = stable_hash(arguments)
                entity.preview = preview
                entity.status = "PENDING"
                entity.result = None
                entity.error_message = None
                entity.expires_at = expires_at
            await db.commit()
            return self._confirmation_payload(entity, token)

    # 将确认记录转换为包含确认标识、令牌、到期时间和操作名称的响应。
    @staticmethod
    def _confirmation_payload(
        entity: ToolConfirmation, token: str
    ) -> dict[str, Any]:
        return {
            "confirmationId": entity.confirmation_id,
            "confirmationToken": token,
            "expiresAt": entity.expires_at.isoformat(),
            "action": "place_order",
        }

    # 使用服务端密钥对幂等键计算 HMAC，生成可重复派生的 URL 安全确认令牌。
    def _deterministic_token(self, idempotency_key: str) -> str:
        digest = hmac.new(
            self._token_secret, idempotency_key.encode("utf-8"), hashlib.sha256
        ).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    async def execute(
        self,
        confirmation_id: str,
        token: str,
        user_id: int,
        request_id: str,
    ) -> dict[str, Any]:
        """校验令牌和归属后幂等执行最终下单，并返回首次执行结果。"""
        async with self.session_factory() as db:
            entity = await db.scalar(
                select(ToolConfirmation)
                .where(ToolConfirmation.confirmation_id == confirmation_id)
                .with_for_update()
            )
            if entity is None:
                raise NotFoundError("确认记录不存在")
            if entity.user_id != user_id:
                raise ForbiddenError("无权执行该确认操作")
            if not secrets.compare_digest(entity.token_hash, self._token_hash(token)):
                raise ForbiddenError("确认令牌无效")
            if entity.status == "SUCCEEDED" and entity.result is not None:
                self._audit(db, entity, request_id, "IDEMPOTENT_REPLAY", {"replayed": True})
                await db.commit()
                return entity.result
            if entity.expires_at <= datetime.now():
                entity.status = "EXPIRED"
                await db.commit()
                raise AiAgentError("确认令牌已过期，请重新生成订单预览", 409, "CONFIRMATION_EXPIRED")
            if entity.status == "EXECUTING":
                raise AiAgentError("确认操作正在执行，请勿重复提交", 409, "CONFIRMATION_EXECUTING")
            if entity.status not in {"PENDING", "FAILED_RETRYABLE"}:
                raise AiAgentError("确认记录当前不可执行", 409, "CONFIRMATION_NOT_EXECUTABLE")
            if stable_hash(entity.arguments) != entity.arguments_hash:
                entity.status = "FAILED_FINAL"
                await db.commit()
                raise AiAgentError("确认参数校验失败", 409, "CONFIRMATION_TAMPERED")
            entity.status = "EXECUTING"
            await db.commit()

        arguments = entity.arguments
        try:
            result = await self.trade_client.place_order(
                arguments["courseIds"],
                arguments.get("couponIds", []),
                arguments["orderId"],
                user_id,
                request_id,
                entity.idempotency_key,
            )
        except Exception as exc:
            # 下单 POST 超时后，下游可能已经提交；使用不可变订单 ID 查询最终结果。
            try:
                existing = await self.trade_client.query_order(
                    arguments["orderId"], user_id, request_id
                )
                result = {
                    "orderId": existing.get("id", arguments["orderId"]),
                    "payAmount": existing.get("realAmount"),
                    "status": existing.get("status"),
                }
            except Exception:
                async with self.session_factory() as db:
                    current = await db.get(ToolConfirmation, confirmation_id)
                    if current is not None:
                        current.status = "FAILED_RETRYABLE"
                        current.error_message = str(exc)[:500]
                        await db.commit()
                raise

        async with self.session_factory() as db:
            current = await db.get(ToolConfirmation, confirmation_id)
            if current is None:
                raise NotFoundError("确认记录不存在")
            current.status = "SUCCEEDED"
            current.result = result
            current.error_message = None
            self._audit(db, current, request_id, "SUCCEEDED", result)
            await db.commit()
        return result

    @staticmethod
    def _audit(
        db: AsyncSession,
        entity: ToolConfirmation,
        request_id: str,
        status: str,
        result: dict[str, Any],
    ) -> None:
        """追加记录确定性写工具的成功或幂等重放审计。"""
        db.add(
            ToolCallRecord(
                request_id=request_id,
                session_id=entity.session_id,
                user_id=entity.user_id,
                agent_type="deterministic_confirmation",
                tool_name="place_order",
                risk_level="CONFIRM_REQUIRED",
                arguments=entity.arguments,
                arguments_hash=entity.arguments_hash,
                confirmation_id=entity.confirmation_id,
                idempotency_key=entity.idempotency_key,
                status=status,
                result_summary={
                    key: value
                    for key, value in result.items()
                    if key in {"orderId", "payAmount", "status", "replayed"}
                },
                result_hash=stable_hash(result),
            )
        )

    @staticmethod
    def _token_hash(token: str) -> str:
        """只保存确认令牌的 SHA-256 摘要，避免明文落库。"""
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
