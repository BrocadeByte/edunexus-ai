import asyncio
import hashlib
import json
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from time import perf_counter
from typing import Annotated, Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ToolCallRecord


class ToolArgumentsError(ValueError):
    """模型生成的工具参数未通过结构校验。"""


class RiskLevel(StrEnum):
    """描述工具的业务副作用等级和允许的执行方式。"""

    READ_ONLY = "READ_ONLY"
    PREVIEW = "PREVIEW"
    CONFIRM_REQUIRED = "CONFIRM_REQUIRED"
    FORBIDDEN = "FORBIDDEN"


class SearchCoursesArgs(BaseModel):
    """模型可填写的课程搜索参数，不包含用户身份。"""

    keyword: str = Field(min_length=1, max_length=100)
    page_no: int = Field(default=1, ge=1, le=100)
    page_size: int = Field(default=5, ge=1, le=10)


class CourseIdArgs(BaseModel):
    """模型可填写的单课程查询参数。"""

    course_id: int = Field(
        gt=0,
        validation_alias=AliasChoices("course_id", "courseId"),
    )


class EmptyArgs(BaseModel):
    """无需模型提供业务参数的只读查询。"""

    model_config = ConfigDict(extra="forbid")


class LearningPageArgs(BaseModel):
    """与 Java PageQuery 字段对应的受限分页参数。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    page_no: int = Field(
        default=1,
        ge=1,
        le=100,
        description="页码，从 1 开始",
        validation_alias=AliasChoices("page_no", "pageNo"),
    )
    page_size: int = Field(
        default=20,
        ge=1,
        le=50,
        description="每页课程数量",
        validation_alias=AliasChoices("page_size", "pageSize"),
    )


class ActionItemsArgs(BaseModel):
    """聚合待办的公开参数，只允许模型控制最终建议数量。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    max_items: int = Field(
        default=5,
        ge=3,
        le=5,
        description="最多返回的待办数量",
        validation_alias=AliasChoices("max_items", "maxItems"),
    )


class PrePlaceOrderArgs(BaseModel):
    """模型可填写的预下单课程列表参数。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    course_ids: list[Annotated[int, Field(gt=0)]] = Field(
        min_length=1,
        max_length=10,
        validation_alias=AliasChoices("course_ids", "courseIds"),
    )


@dataclass(frozen=True)
class ToolContext:
    """由服务端注入的可信工具上下文，模型不能修改这些字段。"""

    request_id: str
    session_id: str
    user_id: int
    agent_type: str


ToolHandler = Callable[[BaseModel, ToolContext], Awaitable[Any]]


@dataclass(frozen=True)
class ToolSpec:
    """声明工具名称、参数模型、副作用等级、Agent 白名单和处理函数。"""

    name: str
    description: str
    risk_level: RiskLevel
    allowed_agents: frozenset[str]
    args_model: type[BaseModel]
    handler: ToolHandler


class ToolRegistry:
    """集中保存工具定义，并按 Agent 和风险等级生成模型工具列表。"""

    def __init__(self, specs: list[ToolSpec]) -> None:
        """构建不可重复命名的工具索引。"""
        self._specs = {spec.name: spec for spec in specs}
        if len(self._specs) != len(specs):
            raise ValueError("工具名称不能重复")

    def require(self, name: str) -> ToolSpec:
        """按名称取得工具定义，未注册时拒绝执行。"""
        try:
            return self._specs[name]
        except KeyError as exc:
            raise ValueError("工具未注册") from exc

    # 按名称登记工具规格，发现同名工具时拒绝覆盖。
    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._specs:
            raise ValueError("工具名称不能重复")
        self._specs[spec.name] = spec

    def schemas_for(self, agent: str) -> list[dict[str, Any]]:
        """仅向模型暴露当前 Agent 可用且无需确定性确认的工具。"""
        schemas = []
        for spec in self._specs.values():
            if agent not in spec.allowed_agents or spec.risk_level in {
                RiskLevel.CONFIRM_REQUIRED,
                RiskLevel.FORBIDDEN,
            }:
                continue
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "parameters": spec.args_model.model_json_schema(),
                    },
                }
            )
        return schemas


class ToolExecutor:
    """统一执行策略校验、参数校验、业务调用和持久化审计。"""

    def __init__(
        self,
        registry: ToolRegistry,
        session_factory: async_sessionmaker[AsyncSession] | None,
        read_singleflight_enabled: bool = True,
    ) -> None:
        """注入工具注册表和可选的审计数据库会话工厂。"""
        self.registry = registry
        self.session_factory = session_factory
        self.read_singleflight_enabled = read_singleflight_enabled
        self._read_lock = asyncio.Lock()
        self._read_tasks: dict[tuple[int, str, str, str], asyncio.Task[Any]] = {}
        self._read_cache: OrderedDict[tuple[int, str, str, str], Any] = OrderedDict()

    async def execute(
        self, name: str, arguments: dict[str, Any], context: ToolContext
    ) -> Any:
        """校验 Agent 权限和工具风险后执行调用，并完整记录结果状态。"""
        from app.memory.budget import request_usage
        usage = request_usage.get()
        if usage and usage.guard:
            await usage.guard()
        started = perf_counter()
        spec = self.registry.require(name)
        arguments_hash = stable_hash(arguments)
        record_id: int | None = None
        status = "RUNNING"
        error_code: str | None = None
        error_message: str | None = None
        result: Any = None

        if context.agent_type not in spec.allowed_agents:
            status, error_code, error_message = (
                "POLICY_REJECTED",
                "AGENT_TOOL_FORBIDDEN",
                "当前智能体无权调用该工具",
            )
        elif spec.risk_level in {RiskLevel.CONFIRM_REQUIRED, RiskLevel.FORBIDDEN}:
            status, error_code, error_message = (
                "POLICY_REJECTED",
                "TOOL_REQUIRES_DETERMINISTIC_FLOW",
                "该操作不能由模型直接执行",
            )

        record_id = await self._start_record(
            spec, arguments, arguments_hash, context, status
        )
        try:
            if error_message:
                raise PermissionError(error_message)
            parsed = spec.args_model.model_validate(arguments)
            if self.read_singleflight_enabled and spec.risk_level == RiskLevel.READ_ONLY:
                result = await self._execute_read_singleflight(spec, parsed, context)
            else:
                result = await spec.handler(parsed, context)
            status = "SUCCEEDED"
            return result
        except asyncio.CancelledError:
            status = "CANCELLED"
            raise
        except ValidationError as exc:
            status, error_code, error_message = "FAILED", "INVALID_ARGUMENTS", str(exc)
            raise ToolArgumentsError("工具参数格式不正确，请按工具参数定义补全后重试") from exc
        except Exception as exc:
            if status != "POLICY_REJECTED":
                status = "FAILED"
                error_code = type(exc).__name__
                error_message = str(exc)
            raise
        finally:
            if usage:
                usage.metrics.record("tool." + spec.name, (perf_counter() - started) * 1000,
                                     status in {"FAILED", "POLICY_REJECTED"})
            await self._finish_record(
                record_id,
                status,
                result,
                error_code,
                error_message,
                int((perf_counter() - started) * 1000),
            )

    async def _execute_read_singleflight(
        self, spec: ToolSpec, parsed: BaseModel, context: ToolContext
    ) -> Any:
        """Share identical in-flight read calls inside one user request."""
        normalized = parsed.model_dump(mode="json", by_alias=False)
        key = (
            context.user_id,
            context.request_id,
            spec.name,
            stable_hash(normalized),
        )
        async with self._read_lock:
            if key in self._read_cache:
                self._read_cache.move_to_end(key)
                return self._read_cache[key]
            task = self._read_tasks.get(key)
            if task is None:
                task = asyncio.create_task(spec.handler(parsed, context))
                self._read_tasks[key] = task
        try:
            result = await task
        except BaseException:
            async with self._read_lock:
                if self._read_tasks.get(key) is task:
                    self._read_tasks.pop(key, None)
            raise
        async with self._read_lock:
            if self._read_tasks.get(key) is task:
                self._read_tasks.pop(key, None)
            self._read_cache[key] = result
            self._read_cache.move_to_end(key)
            while len(self._read_cache) > 256:
                self._read_cache.popitem(last=False)
        return result

    async def _start_record(
        self,
        spec: ToolSpec,
        arguments: dict[str, Any],
        arguments_hash: str,
        context: ToolContext,
        status: str,
    ) -> int | None:
        """在业务调用前写入工具请求、可信上下文和脱敏后的参数。"""
        if self.session_factory is None:
            return None
        async with self.session_factory() as db:
            record = ToolCallRecord(
                request_id=context.request_id,
                session_id=context.session_id,
                user_id=context.user_id,
                agent_type=context.agent_type,
                tool_name=spec.name,
                risk_level=spec.risk_level.value,
                arguments=redact(arguments),
                arguments_hash=arguments_hash,
                status=status,
            )
            db.add(record)
            await db.commit()
            await db.refresh(record)
            return record.id

    async def _finish_record(
        self,
        record_id: int | None,
        status: str,
        result: Any,
        error_code: str | None,
        error_message: str | None,
        latency_ms: int,
    ) -> None:
        """在工具结束后更新状态、耗时、结果摘要和脱敏异常。"""
        if self.session_factory is None or record_id is None:
            return
        async with self.session_factory() as db:
            record = await db.get(ToolCallRecord, record_id)
            if record is None:
                return
            record.status = status
            record.result_summary = summarize(result)
            record.result_hash = stable_hash(result) if result is not None else None
            record.error_code = error_code
            record.error_message = (error_message or "")[:500] or None
            record.latency_ms = latency_ms
            await db.commit()


def stable_hash(value: Any) -> str:
    """对结构化数据进行稳定序列化并计算 SHA-256 摘要。"""
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def redact(value: dict[str, Any]) -> dict[str, Any]:
    """隐藏审计参数中的令牌、密码和授权信息。"""
    sensitive = {"token", "confirmation_token", "password", "authorization"}
    return {key: "***" if key.lower() in sensitive else item for key, item in value.items()}


def summarize(value: Any) -> dict[str, Any] | None:
    """提取允许审计的结果字段，避免保存完整业务响应。"""
    if value is None:
        return None
    if isinstance(value, dict):
        allowed = {"id", "orderId", "totalAmount", "payAmount", "status", "pages", "total"}
        summary = {key: item for key, item in value.items() if key in allowed}
        return summary or {"keys": sorted(value.keys())[:20]}
    if isinstance(value, list):
        return {"count": len(value)}
    return {"type": type(value).__name__}
