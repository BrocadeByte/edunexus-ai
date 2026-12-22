"""将 LangGraph 的模型片段和节点更新归并为一份可持久化的公开回答。"""

from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk

from app.services.frontend_params import frontend_tool_params
from app.services.order_preview import ORDER_PREVIEW_NOTICE

AGENT_NODES = {"recommend", "consult", "knowledge", "buy", "general"}


@dataclass
class StreamOutput:
    parts: list[str] = field(default_factory=list)
    route: str | None = None
    params: dict = field(default_factory=dict)
    error: str | None = None

    def consume(self, mode: str, data: Any) -> str:
        """只转发回答节点的可见文本，过滤工具指令和内部路由。"""
        content = ""
        if mode == "messages":
            message, metadata = data
            if (
                metadata.get("langgraph_node") in AGENT_NODES
                and isinstance(message, (AIMessage, AIMessageChunk))
                and not getattr(message, "tool_calls", None)
            ):
                content = self._content(message)
        elif mode == "updates":
            for node, update in data.items():
                if not isinstance(update, dict):
                    continue
                if node == "route":
                    self.route = update.get("route", self.route)
                elif node in AGENT_NODES:
                    if not self.params and update.get("params"):
                        self.params = frontend_tool_params(update["params"])
                    self.error = update.get("error", self.error)
                    if not self.parts and not content and update.get("answer"):
                        content = str(update["answer"])
        if content:
            self.parts.append(content)
        return content

    def order_notice(self) -> str:
        if "prePlaceOrder" not in self.params or ORDER_PREVIEW_NOTICE in "".join(self.parts):
            return ""
        notice = ("\n\n" if self.parts else "") + ORDER_PREVIEW_NOTICE
        self.parts.append(notice)
        return notice

    @staticmethod
    def _content(message: Any) -> str:
        content = getattr(message, "content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            )
        return ""
