"""Opt-in integration checks against the running gateway, MySQL, Redis and model.

Run from the module directory. Set CONTEXT_TEST_PASSWORD in the process environment.
Only new, labeled sessions belonging to the supplied test account are written.
Synthetic historical turns are labeled in AgentRun.model. No orders are placed.
The report contains test-session IDs and assertions, never credentials or tokens.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.db.models import AgentRun, ChatMessage, ChatSessionMemory
from app.db.session import Database
from app.memory.budget import ContextBudget
from app.memory.context import ContextBundle
from app.memory.retrieval import HistoryQuery, HistoryRetriever
from app.repositories.memory import MemoryRepository
from app.repositories.session import SessionRepository


class LiveCheck:
    # 检查目标数据库和上下文记忆开关，初始化数据库、HTTP 客户端及可续写报告。
    def __init__(self, args):
        self.args = args
        self.settings = get_settings()
        assert make_url(self.settings.database_url).database == args.database
        assert self.settings.context_memory_enabled
        self.db = Database(self.settings)
        self.http = httpx.AsyncClient(base_url=args.api, timeout=90, trust_env=False,
                                     headers={"Origin": args.origin})
        self.report_path = Path(args.report)
        self.report = json.loads(self.report_path.read_text("utf-8")) if self.report_path.exists() else {}

    # 使用环境变量中的测试密码登录，确认用户身份并记录联调环境信息。
    async def login(self):
        r = await self.http.post("/as/accounts/login", json={"username": self.args.username,
            "password": os.environ["CONTEXT_TEST_PASSWORD"], "type": 1})
        result = r.json()
        assert result["code"] == 200, (r.status_code, result.get("msg"))
        self.http.headers["authorization"] = result["data"]
        me = (await self.http.get("/us/users/me")).json()
        assert me["code"] == 200
        self.user_id = int(me["data"]["id"])
        assert not self.report.get("user_id") or self.report["user_id"] == self.user_id
        self.report.update(user_id=self.user_id, database=self.args.database,
                           model=self.settings.chat_model, api=self.args.api)

    # 创建专用联调会话并按阶段命名，将会话标识保存到报告中。
    async def session(self, label):
        result = (await self.http.post("/ais/session")).json()
        assert result["code"] == 200, result
        sid = result["data"]["sessionId"]
        self.report[label + "_session"] = sid
        rename = await self.http.put("/ais/session/history", params={
            "sessionId": sid, "title": "上下文联调-" + label})
        assert rename.json()["code"] == 200
        return sid

    # 发送真实聊天请求并校验 SSE 事件，聚合回答及卡片，首段文本到达时可触发回调。
    async def chat(self, sid, question, on_text=None, allow_error=False):
        events = []
        async with self.http.stream("POST", "/ais/chat", json={"sessionId": sid, "question": question}) as r:
            assert r.status_code == 200 and "text/event-stream" in r.headers.get("content-type", "")
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                assert event["eventType"] in (1001, 1002, 1003, 1004)
                events.append(event)
                if on_text and event["eventType"] == 1001 and event.get("eventData"):
                    callback, on_text = on_text, None
                    await callback()
        assert events and events[-1]["eventType"] == 1002, events
        errors = [e["eventData"] for e in events if e["eventType"] == 1004]
        assert allow_error or not errors, errors
        return {"answer": "".join(e.get("eventData") or "" for e in events if e["eventType"] == 1001),
                "types": sorted({e["eventType"] for e in events}), "errors": errors,
                "params": [e["eventData"] for e in events if e["eventType"] == 1003]}

    # 校验会话归属后读取消息、记忆游标、业务状态及运行记录，形成验证快照。
    async def snapshot(self, sid):
        async with self.db.session_factory() as db:
            await SessionRepository(db).require_owned(sid, self.user_id)
            rows = (await db.scalars(select(ChatMessage).where(ChatMessage.session_id == sid)
                                    .order_by(ChatMessage.sequence))).all()
            memory = await db.get(ChatSessionMemory, (self.user_id, sid))
            runs = (await db.scalars(select(AgentRun).where(AgentRun.session_id == sid)
                                    .order_by(AgentRun.create_time))).all()
            return {"rows": [{"id": r.id, "sequence": r.sequence, "role": r.role,
                    "content": r.content, "digest": hashlib.sha256(r.content.encode()).hexdigest()} for r in rows],
                    "summary_upto": memory.summary_upto_sequence if memory else None,
                    "summary_present": bool(memory and memory.summary),
                    "business_state": memory.business_state_json if memory else None,
                    "runs": [{"status": r.status, "route": r.route, "input": r.prompt_tokens,
                              "output": r.completion_tokens, "model": r.model} for r in runs]}

    # 验证两轮短对话能记住暗号、保留四条原文且不触发摘要，并记录运行用量。
    async def smoke(self):
        sid = await self.session("smoke")
        first = await self.chat(sid, "这是专用上下文测试：请记住我的练习暗号是海棠四十七。只简短确认。")
        second = await self.chat(sid, "我刚才设置的练习暗号是什么？只回答暗号。")
        state = await self.snapshot(sid)
        assert "海棠四十七" in second["answer"], second
        assert len(state["rows"]) == 4 and state["summary_upto"] == 0, state
        assert all(r["status"] == "COMPLETED" and r["input"] is not None for r in state["runs"]), state["runs"]
        self.report["smoke"] = {"passed": True, "events": [first["types"], second["types"]],
                                "raw_count": 4, "summary_upto": 0, "runs": state["runs"]}

    async def seed(self, sid, turns, start):
        # Controlled fixture data, explicitly NOT represented as live model output.
        async with self.db.session_factory() as db:
            repo = SessionRepository(db)
            for number in range(start, start + turns):
                rid = "memory-fixture-" + uuid4().hex
                await repo.start_run(rid, sid, self.user_id, "integration-seed-no-model")
                user = ("练习预算是五百元，每天学习半小时。" if number == 1 else "") + (
                    f"第{number}次测试练习：我在学习 Python 列表，示例是 nums = [3, 1, 2]。"
                    "请讲解如何排序，以及原列表是否会被修改。只讨论这个练习，没有新的课程购买决定。" * 2)
                assistant = ("测试夹具回答：sorted(nums) 返回新的排序列表，nums.sort() 在原列表上排序。"
                             "这只是相同练习的重复说明，列表元素为三个整数，没有执行任何购买操作。" * 2)
                await repo.add_message(sid, self.user_id, rid, "user", user)
                await repo.add_message(sid, self.user_id, rid, "assistant", assistant)
                await repo.finish_run(rid, "COMPLETED")

    # 分两轮追加测试历史，验证摘要游标增量推进、原文不变、尾部连续及历史补查限额。
    async def memory(self):
        sid = await self.session("memory")
        await self.seed(sid, 10, 1)
        passes = []
        for iteration in range(2):
            if iteration:
                await self.seed(sid, 8, 11)
            before = await self.snapshot(sid)
            h = len(before["rows"])
            old_s = before["summary_upto"] or 0
            question = f"联调第{iteration + 1}轮：我之前设定的练习预算和每天学习时间分别是多少？只回答这两个条件。"
            answer = await self.chat(sid, question)
            after = await self.snapshot(sid)
            s = after["summary_upto"]
            assert s is not None and old_s < s <= h and after["summary_present"], {"s": s, "h": h, "old_s": old_s}
            assert after["rows"][:h] == before["rows"], "Original rows were modified"
            assert len(after["rows"]) == h + 2
            assert sum(r["content"] == question for r in after["rows"]) == 1
            async with self.db.session_factory() as db:
                repo = MemoryRepository(SessionRepository(db), sid, self.user_id)
                suffix = await repo.page(s, h, 128, 2000)
                assert [r["sequence"] for r in suffix] == list(range(s + 1, h + 1))
                bundle = ContextBundle(summary_upto=s, history_upto=h, recent=suffix)
                retriever = HistoryRetriever(repo, bundle, self.settings, ContextBudget(self.settings).counter)
                recall = await retriever.retrieve(HistoryQuery(keywords=["nums = [3, 1, 2]"], sequence_to=s))
                assert recall["status"] == "matched" and all(r["sequence"] <= s for r in recall["messages"])
                second = await retriever.retrieve(HistoryQuery(keywords=["nums"]))
                assert second["status"] == "budget_exhausted"
            passes.append({"before_s": old_s, "after_s": s, "h": h, "raw_count": h + 2,
                           "originals_unchanged": True, "suffix_contiguous": True,
                           "question_stored_once": True, "recall_ids": [r["message_id"] for r in recall["messages"]],
                           "answer": answer["answer"], "events": answer["types"]})
            self.report["memory"] = {"passed": len(passes) == 2, "passes": passes,
                                      "synthetic_history": True, "real_model_and_mysql": True}
            self.save()
            print(json.dumps({"memory_pass": passes[-1]}, ensure_ascii=False), flush=True)

    # 验证课程展示写入业务状态，且无法确认展示顺序时对序号追问进行澄清。
    async def course(self):
        sid = await self.session("course")
        result = await self.chat(sid, "请用关键词 Java 搜索平台课程，展示两门课程供我了解，只查询和推荐。")
        state = await self.snapshot(sid)
        assert result["params"] and state["business_state"].get("display_batches"), result
        clarify = await self.chat(sid, "第二门课程适合我吗？")
        assert not clarify["params"] and "课程" in clarify["answer"], clarify
        self.report["course"] = {"passed": True, "events": result["types"],
                                 "state": state["business_state"], "clarification": clarify["answer"]}

    # 通过真实聊天补查旧代码示例，并确认历史原文未被修改且新增问答完整保存。
    async def recall(self):
        sid = self.report["memory_session"]
        before = await self.snapshot(sid)
        result = await self.chat(sid, '请补查之前“nums = [3, 1, 2]”这个示例，写出原代码并说明 sorted(nums) 的结果。只根据历史原文作答。')
        after = await self.snapshot(sid)
        assert "nums" in result["answer"] and "sorted" in result["answer"], result
        assert "预算已耗尽" not in result["answer"] and "无法直接引用" not in result["answer"], result
        assert after["rows"][:len(before["rows"])] == before["rows"]
        assert len(after["rows"]) == len(before["rows"]) + 2
        self.report["recall"] = {"passed": True, "events": result["types"],
                                 "answer": result["answer"], "raw_count": len(after["rows"]),
                                 "summary_upto": after["summary_upto"], "runs": after["runs"][-1:]}

    # 在流式回答期间验证重复请求被拒绝、停止状态正确，并检查会话可继续使用。
    async def cancel(self):
        sid = await self.session("cancel")
        nested = {}
        # 在首段回答后发起重复请求，再调用停止接口以验证并发保护和取消流程。
        async def stop():
            nested["duplicate"] = await self.chat(sid, "重复请求不应该进入原文", allow_error=True)
            r = await self.http.post("/ais/chat/stop", params={"sessionId": sid})
            assert r.json()["code"] == 200
        result = await self.chat(sid, "请详细讲解 Python 迭代器，给出十五个例子，每个例子都解释执行过程。", on_text=stop)
        state = await self.snapshot(sid)
        assert nested["duplicate"]["errors"], nested
        assert state["runs"][-1]["status"] == "CANCELLED", state["runs"]
        assert all(r["content"] != "重复请求不应该进入原文" for r in state["rows"])
        resumed = await self.chat(sid, "现在可以继续了吗？只简短回复。")
        self.report["cancel"] = {"passed": True, "events": result["types"],
                                 "duplicate_events": nested["duplicate"]["types"],
                                 "resumed_events": resumed["types"], "partial_saved": len(state["rows"]) == 2}

    # 将当前各阶段联调结果以保留中文的格式写入报告文件。
    def save(self):
        self.report_path.write_text(json.dumps(self.report, ensure_ascii=False, indent=2), "utf-8")

    # 执行选定联调阶段，并在成功或失败后保存报告、关闭网络客户端和数据库连接。
    async def run(self):
        self.report[self.args.phase] = {"passed": False}
        try:
            await self.login()
            await getattr(self, self.args.phase)()
            print(json.dumps(self.report.get(self.args.phase), ensure_ascii=False), flush=True)
        finally:
            self.save()
            await self.http.aclose()
            await self.db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=["smoke", "memory", "course", "cancel", "recall"])
    parser.add_argument("--username", required=True)
    parser.add_argument("--database", default="tj_aigc")
    parser.add_argument("--origin", default="http://www.tianji.com")
    parser.add_argument("--api", default="http://api.tianji.com")
    parser.add_argument("--report", default=str(Path(tempfile.gettempdir()) / "tjxt-context-memory-live.json"))
    asyncio.run(LiveCheck(parser.parse_args()).run())
