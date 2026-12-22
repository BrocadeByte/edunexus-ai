"""补查摘要没有保留的旧细节：从当前会话原文中找证据，预检和模型共用一次查询额度。"""
import asyncio
import re
from datetime import datetime

import structlog
from pydantic import BaseModel, ConfigDict, Field

from app.memory.budget import request_usage
from app.tools.governance import RiskLevel, ToolArgumentsError, ToolSpec

logger = structlog.get_logger(__name__)


# 模型可以提出关键词、消息主键、序号或时间范围；用户身份、会话和历史上界由服务端固定。
class HistoryQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keywords: list[str] = Field(default_factory=list, max_length=4)
    source_message_ids: list[int] = Field(default_factory=list, max_length=3)  # chat_message 主键。
    sequence_from: int = Field(default=1, ge=1)
    sequence_to: int = Field(default=2147483647, ge=1)
    created_after: datetime | None = None
    created_before: datetime | None = None
    content_offset: int = Field(default=0, ge=0, le=1000000)  # 无关键词时从这个字符偏移读取。


class HistoryRetriever:
    """本次请求专用的只读历史补查器，查到的消息会追加到 ContextBundle.recalled。"""

    def __init__(self, repository, bundle, settings, counter):
        """注入当前会话的 MemoryRepository、上下文资料包、配置和计数器。"""
        self.repo, self.bundle, self.settings, self.counter = repository, bundle, settings, counter
        self.used = False  # 预检和所有 Worker 共用，整次请求最多发起一次补查。
        self.lock = asyncio.Lock()

    async def retrieve(self, query: HistoryQuery) -> dict:
        """校验查询参数，在共享锁内消耗查询额度，并限制数据库查询时间。"""
        if any(not word.strip() or len(word) > 80 for word in query.keywords):
            raise ToolArgumentsError("历史关键词须为 1～80 个字符")
        async with self.lock:
            if self.used:
                return {"status": "budget_exhausted", "messages": [],
                        "use_existing_recalled": bool(self.bundle.recalled),
                        "available_source_ids": [row["message_id"] for row in self.bundle.recalled]}
            self.used = True
            try:
                result = await asyncio.wait_for(self._search(query), self.settings.history_recall_timeout_seconds)
                self.bundle.recall_status = result["status"]
                return result
            except TimeoutError:
                await self.repo.db.rollback()
                self.bundle.recall_status = "timeout"
                return {"status": "timeout", "messages": []}

    async def _search(self, query: HistoryQuery) -> dict:
        """查找命中片段及必要同轮邻居，去重、限制总大小后加入本次上下文。"""
        # 只查近期原文之前的旧消息，且不能超过固定历史上界 H；身份和 H 不能由模型修改。
        upto = min(self.bundle.history_upto,
                   self.bundle.recent[0]["sequence"] - 1 if self.bundle.recent else self.bundle.history_upto)
        if not query.keywords and not query.source_message_ids and query.sequence_to == 2147483647 \
                and query.sequence_from == 1 and not query.created_after and not query.created_before:
            return {"status": "needs_specific_query", "messages": []}
        matches = await self.repo.search(upto=upto, keywords=query.keywords,
            message_ids=query.source_message_ids, sequence_from=query.sequence_from,
            sequence_to=query.sequence_to, created_after=query.created_after,
            created_before=query.created_before, limit=self.settings.history_recall_top_k,
            chars=self.settings.context_message_chunk_chars, content_offset=query.content_offset)
        seen = {row["message_id"] for row in self.bundle.recent + self.bundle.recalled}
        # 只读紧邻直接命中的序号，避免跨度很大时扫过整段历史。
        candidates = {row["sequence"]: row for row in matches}
        adjacent = {seq for hit in candidates for seq in (hit - 1, hit + 1)
                    if 1 <= seq <= upto and seq not in candidates}
        if adjacent:
            for row in await self.repo.neighbors(adjacent, self.settings.context_message_chunk_chars):
                seq = row["sequence"]
                if any(abs(seq - hit["sequence"]) == 1 and row["request_id"] == hit["request_id"]
                       for hit in matches):
                    candidates[seq] = row
        selected = []
        hit_ids = {row["message_id"] for row in matches}
        # 先给直接命中消息分配空间，再考虑邻居；最后统一恢复成消息序号顺序。
        for row in sorted(candidates.values(), key=lambda row: (row["message_id"] not in hit_ids, row["sequence"])):
            if row["message_id"] in seen:
                continue
            if self.counter.count(selected + [row]) > self.settings.history_recall_max_tokens:
                # 片段仍放不下时缩短文字，并明确标记 truncated，保留主键供追溯原文。
                row = dict(row)
                while row["content"] and self.counter.count(selected + [row]) > self.settings.history_recall_max_tokens:
                    row["content"] = row["content"][:len(row["content"]) // 2]
                    row["truncated"] = True
                if not row["content"]:
                    continue
            selected.append(row)
            seen.add(row["message_id"])
        selected.sort(key=lambda row: row["sequence"])
        self.bundle.recalled.extend(selected)
        logger.info("history_recalled", source_ids=[row["message_id"] for row in selected],
                    tokens=self.counter.count(selected), estimated=self.counter.estimated)
        return {"status": "matched" if selected else "not_found", "messages": selected}

    async def preflight(self, question: str) -> None:
        """回答前检查明确的旧消息引用，有消息编号或引号关键词时提前补查。"""
        # 模糊的“之前说过什么”交给回答模型决定查询条件；预检也占用同一查询额度。
        source = re.search(r"(?:消息|message)[ #编号：:]*(\d+)", question, re.I)
        quoted = re.search(r"(?:之前|以前|上次).*?[“\"「](.{1,80}?)[”\"」]", question)
        if source:
            await self.retrieve(HistoryQuery(source_message_ids=[int(source[1])]))
        elif quoted:
            await self.retrieve(HistoryQuery(keywords=[quoted[1]]))
        elif re.search(r"之前|以前|上次", question) and self.bundle.reference.get("source_message_id"):
            await self.retrieve(HistoryQuery(source_message_ids=[self.bundle.reference["source_message_id"]]))


def history_tool_spec() -> ToolSpec:
    """创建 recall_history 的注册信息，接入已有工具权限、参数校验和审计流程。"""
    async def handler(args, context):
        """从请求上下文取补查器并核对身份，防止借用其他请求或用户的会话资料。"""
        usage = request_usage.get()
        if not usage or not usage.retriever:
            return {"status": "unavailable", "messages": []}
        retriever = usage.retriever
        if (context.user_id != retriever.repo.user_id or context.session_id != retriever.repo.session_id
                or context.request_id != usage.request_id):
            raise PermissionError("历史查询身份不匹配")
        return await retriever.retrieve(args)

    return ToolSpec(name="recall_history",
        description="只读补查当前会话窗口外原文。当缺少之前例子、代码或条件的证据时使用。"
                    "按关键词、消息编号或范围查询；整次请求最多一次。没有结果必须澄清，不得编造。",
        risk_level=RiskLevel.READ_ONLY, allowed_agents=frozenset({"recommend", "consult", "knowledge", "buy", "general"}),
        args_model=HistoryQuery, handler=handler)
