"""统一管理模型输入空间：历史预留、摘要预算、工具结果限制和模型用量统计。

ContextBuilder 先用 history_allowance 判断历史是否需要压缩；
BudgetedModel 在每次真正调用模型前，再用 fit 检查已经组装好的完整输入。
"""
import inspect
import json
import math
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog
from langchain_core.messages import HumanMessage, ToolMessage

from app.core.chat_metrics import ChatMetrics
from app.core.config import Settings

logger = structlog.get_logger(__name__)


class ContextOverflow(ValueError):
    def __init__(self):
        """必要输入仍放不下时，提供统一的用户提示，交由调用方处理。"""
        super().__init__("本次问题或必要上下文过长，请缩小问题范围或分段提问。")


def serial(value: Any) -> str:
    """将字典、消息等转成保留中文的 JSON，用于模型输入和空间估算。"""
    return json.dumps(value, ensure_ascii=False, default=lambda obj:
                      obj.model_dump() if hasattr(obj, "model_dump") else str(obj))


class TokenCounter(Protocol):
    """计数器需要满足的接口，可注入实际模型的 tokenizer 替换默认字符估算。"""

    estimated: bool

    # 返回输入占用的 token 数；estimated 表示这个数是否只是估算。
    def count(self, value: Any) -> int: ...


class ConservativeCounter:
    """默认字符加权估算，不是 OpenAI、Qwen 等模型的精确 tokenizer。"""
    estimated = True

    def count(self, value: Any) -> int:
        """ASCII 字符按约 0.5、其他字符按约 1.5 估算，再加 16 的固定余量。"""
        text = value if isinstance(value, str) else serial(value)
        return math.ceil(sum(1 if ord(char) < 128 else 3 for char in text) / 2) + 16


@dataclass
class RequestUsage:
    """一个请求共享的模型用量、历史补查器和运行检查函数。"""

    request_id: str
    calls: list[dict] = field(default_factory=list)
    retriever: Any = None
    guard: Any = None
    metrics: ChatMetrics = field(default_factory=ChatMetrics)

    def report(self, status, route=None):
        prompt, completion = self.totals()
        logger.info("chat_request_metrics", request_id=self.request_id, status=status, route=route,
                    prompt_tokens=prompt, completion_tokens=completion, **self.metrics.fields())

    def totals(self) -> tuple[int | None, int | None]:
        """汇总所有调用的实际输入、输出 token；任一调用缺失用量时返回两个 None。"""
        # AgentRun 只保存提供商返回的实际用量，不把估算与实际值混加，也不把未知当作 0。
        if not self.calls or any(call["actual_input"] is None or call["actual_output"] is None
                                 for call in self.calls):
            return None, None
        return (sum(call["actual_input"] for call in self.calls),
                sum(call["actual_output"] for call in self.calls))


# 请求上下文中的共享对象：同一请求的路由、摘要、Worker 共用，不同请求相互隔离。
request_usage: ContextVar[RequestUsage | None] = ContextVar("context_usage", default=None)


class ContextBudget:
    """计算输入上限，并为系统提示、当前问题、摘要、原文和工具结果分配空间。"""

    def __init__(self, settings: Settings, counter: TokenCounter | None = None, schemas_by_agent=None):
        """接收配置、可选计数器及各类 Agent 的工具定义；未传计数器时使用字符估算。"""
        self.settings = settings
        self.counter = counter or ConservativeCounter()
        self.schemas_by_agent = schemas_by_agent or {}

    def history_allowance(self, question: str) -> int:
        """计算本次还能放多少历史原文；question 越长，原文可用空间通常越少。"""
        from app.graph.prompts import AGENT_PROMPTS, TECHNICAL_RESPONSE_PROMPT
        from app.memory.context import DATA_RULES
        # 回答方向尚未确定，先按各类 Agent 中最大的固定开销预留。
        fixed = max(self.count([("system", prompt + (TECHNICAL_RESPONSE_PROMPT if agent == "knowledge" else "")),
                                 ("system", DATA_RULES), ("human", question)],
                                self.schemas_by_agent.get(agent, []))
                    for agent, prompt in AGENT_PROMPTS.items())
        cfg = self.settings
        # 总输入上限减去固定开销、摘要、补查、业务状态，再留 600 余量，剩下才给原文。
        return self.limit() - fixed - cfg.summary_max_tokens - cfg.history_recall_max_tokens \
            - cfg.business_state_max_tokens - 600

    def limit(self, purpose: str = "answer") -> int:
        """取应用输入上限、模型输入上限、模型窗口扣除输出预留后的最小值。"""
        cfg = self.settings
        maximum = min(cfg.context_input_max_tokens, cfg.model_input_max_tokens or 10**9,
                      cfg.model_context_max_tokens - cfg.context_output_reserved_tokens
                      - cfg.context_safety_tokens)
        # 路由和摘要还各自受更小的专用输入上限约束。
        if purpose == "routing":
            maximum = min(maximum, cfg.routing_input_max_tokens)
        if purpose == "summary":
            maximum = min(maximum, cfg.summary_input_max_tokens)
        return max(0, maximum)

    def count(self, messages: Any, schemas: Any = None) -> int:
        """统计完整消息和工具/结构化输出定义的开销，避免只计算正文而漏算 Schema。"""
        return self.counter.count(messages) + (self.counter.count(schemas) if schemas else 0)

    def fit(self, messages: Any, schemas: Any, purpose: str) -> Any:
        """检查完整输入；超限时尝试精简普通工具结果，仍放不下则抛出 ContextOverflow。

        当前问题不会被静默截断；摘要生成由 ContextBuilder 负责，这里不调用摘要模型。
        """
        if self.count(messages, schemas) <= self.limit(purpose):
            return messages
        if isinstance(messages, list):
            # 用户画像为可选资料，优先保留本轮问题和会话上下文。
            trimmed = [m for m in messages
                       if not (isinstance(m, HumanMessage) and m.name == "learning_profile")]
            if len(trimmed) < len(messages):
                messages = trimmed
                if self.count(messages, schemas) <= self.limit(purpose):
                    return messages
            # 将工具结果精简成仍然合法的 JSON，保留工具调用与结果之间的 ID 对应关系。
            # 不通过重新执行工具来解决超限；历史补查结果已经有独立预算，这里不再精简。
            projected = []
            for message in messages:
                if isinstance(message, ToolMessage) and message.name != "recall_history":
                    try:
                        data = json.loads(message.content)
                    except (ValueError, TypeError):
                        data = {}
                    data = project_tool(data)
                    message = message.model_copy(update={"content": serial(data)})
                projected.append(message)
            if self.count(projected, schemas) <= self.limit(purpose):
                return projected
        raise ContextOverflow()


def project_tool(value: Any) -> Any:
    """递归保留工具结果的常用字段，限制列表与文字长度，并用标记说明内容已省略。"""
    allowed = {"id", "name", "courseId", "orderId", "status", "price", "total", "pages",
               "list", "courses", "totalAmount", "payAmount", "error", "description"}
    if isinstance(value, dict):
        result = {key: project_tool(item) for key, item in value.items() if key in allowed}
        result["context_projected"] = True
        return result
    if isinstance(value, list):
        return [project_tool(item) for item in value[:10]]
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + " [内容已省略]"
    return value


class BudgetedModel:
    """包装原模型，在每次 ainvoke 前检查预算，调用后统计用量，保留原流式回调机制。"""
    def __init__(self, model, budget: ContextBudget, schemas=None, purpose="answer", node=None,
                 structured_raw=False):
        """保存底层模型和预算；purpose 区分回答、路由、摘要，node 用于标记日志来源。"""
        self.model, self.budget = model, budget
        self.schemas, self.purpose = schemas, purpose
        self.node, self.structured_raw = node, structured_raw

    def for_node(self, node):
        """复用模型与预算，给某个图节点创建带节点名称的包装对象。"""
        return BudgetedModel(self.model, self.budget, self.schemas, self.purpose, node,
                             self.structured_raw)

    def bind_tools(self, schemas):
        """绑定工具定义，并把这些定义保存在包装对象中，后续每次调用都计入输入预算。"""
        bound = self.model.bind_tools(schemas) if hasattr(self.model, "bind_tools") else self.model
        return BudgetedModel(bound, self.budget, schemas, self.purpose, self.node)

    def with_structured_output(self, schema):
        """绑定结构化输出格式；SummaryOutput 使用摘要预算，其他结构使用路由预算。"""
        purpose = "summary" if schema.get("title") == "SummaryOutput" else "routing"
        method = self.model.with_structured_output
        include_raw = "include_raw" in inspect.signature(method).parameters
        # 底层模型支持时保留原始响应以读取实际用量，但业务代码仍只接收解析后的结果。
        bound = method(schema, include_raw=True) if include_raw else method(schema)
        return BudgetedModel(bound, self.budget, schema, purpose,
                             "summary" if purpose == "summary" else self.node, include_raw)

    async def ainvoke(self, messages, **kwargs):
        """检查请求状态和输入大小，执行一次模型调用，然后记录这一次完整调用的用量。"""
        usage = request_usage.get()
        if usage and usage.guard:
            await usage.guard()
        messages = self.budget.fit(messages, self.schemas, self.purpose)
        estimated_input = self.budget.count(messages, self.schemas)
        with usage.metrics.stage("model." + self.purpose) if usage else nullcontext():
            response = await self.model.ainvoke(messages, **kwargs)
        raw = response.get("raw") if self.structured_raw else response
        metadata = getattr(raw, "usage_metadata", None) or {}
        # 兼容接口可能返回 token_usage: null；缺少用量统计不能让有效回答变成失败。
        provider = (getattr(raw, "response_metadata", None) or {}).get("token_usage") or {}
        call = {"purpose": self.purpose, "input_tokens": estimated_input,
                "node": self.node,
                "estimated": self.budget.counter.estimated,
                "output_tokens_estimate": self.budget.counter.count(raw),
                "actual_input": metadata.get("input_tokens", provider.get("prompt_tokens")),
                "actual_output": metadata.get("output_tokens", provider.get("completion_tokens"))}
        if usage:
            # 只在完整调用返回后累计一次，不重复累加流式文本片段。
            usage.calls.append(call)
        logger.info("context_model_usage", request_id=usage.request_id if usage else None, **call)
        if self.structured_raw:
            if response.get("parsing_error"):
                raise response["parsing_error"]
            return response["parsed"]
        return response
