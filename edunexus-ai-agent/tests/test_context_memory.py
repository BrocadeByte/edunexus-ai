"""SQLite + controlled models: persistence/input contracts, not model accuracy."""
import asyncio
import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.db.base import Base
from app.db.models import AgentRun, ChatMessage, ChatSessionMemory
from app.graph.builder import build_graph
from app.memory.budget import BudgetedModel, ContextBudget, ContextOverflow, RequestUsage, request_usage, serial
from app.memory.business import prepare_business_state, resolve_reference
from app.memory.context import ContextBuilder, ContextBundle
from app.memory.retrieval import HistoryQuery, HistoryRetriever, history_tool_spec
from app.memory.run_store import RunStore
from app.repositories.memory import MemoryRepository
from app.repositories.session import SessionRepository
from app.schemas.chat import ChatRequest
from app.services.chat import ChatService
from app.tools.governance import ToolContext, ToolExecutor, ToolRegistry


# 创建内存数据库、测试会话及记忆仓储，并在测试结束后释放连接。
@pytest.fixture
async def storage():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        repo = SessionRepository(db)
        await repo.create("s", 7)
        yield repo, MemoryRepository(repo, "s", 7), factory
    await engine.dispose()


# 生成启用上下文记忆且不依赖外部模型密钥和 Redis 的测试配置。
def config(**values):
    return Settings(_env_file=None, context_memory_enabled=True, model_api_key=None,
                    redis_url=None, **values)


# 按连续序号写入交替问答及运行记录，首条消息携带预算事实供摘要验证。
async def seed(repo, count=20, start=1, width=30):
    for number in range(start, start + count):
        request_id = f"seed-{(number - 1) // 2}"
        if number % 2:
            await repo.start_run(request_id, "s", 7, "fake")
        text = "budget=500; " if number == 1 else ""
        text += f"HISTORY_{number:03}_MARKER " + "x" * width
        await repo.add_message("s", 7, request_id,
                               "user" if number % 2 else "assistant", text)
        if not number % 2:
            await repo.finish_run(request_id, "COMPLETED")


class ControlledModel:
    # 初始化受控模型的输入记录、摘要失败开关和工具绑定状态。
    def __init__(self):
        self.summary_inputs = []
        self.route_inputs = []
        self.answer_inputs = []
        self.fail_summary = False
        self.block_summary = None
        self.schemas = []

    # 创建模拟结构化模型，按输出结构区分路由与摘要请求。
    def with_structured_output(self, schema):
        parent = self

        class Structured:
            # 记录并返回可控的路由或摘要结果，支持模拟摘要失败和阻塞。
            async def ainvoke(self, messages):
                if schema["title"] == "SummaryOutput":
                    data = json.loads(messages[-1][1])
                    parent.summary_inputs.append(data)
                    if parent.block_summary:
                        parent.block_summary.set()
                        await asyncio.Event().wait()
                    if parent.fail_summary:
                        raise RuntimeError("fake summary failure")
                    facts = list(data["old_facts"])
                    for row in data["messages"]:
                        if "budget=500" in row["content"] and not facts:
                            facts.append({"text": "budget=500", "source_sequence": row["sequence"],
                                "source_message_id": row["message_id"], "kind": "user_statement",
                                "topic_status": "current"})
                    return {"summary": "Learning constraints; " + ("budget=500" if facts else "history"),
                            "facts": facts,
                            "processed_sequences": [row["sequence"] for row in data["messages"]]}
                parent.route_inputs.append(messages)
                return {"agent": "knowledge", "reason": "controlled"}
        return Structured()

    # 记录绑定的工具结构并返回当前模型替身。
    def bind_tools(self, schemas):
        self.schemas = schemas
        return self

    # 记录回答输入，并返回带固定用量元数据的模拟回答。
    async def ainvoke(self, messages):
        self.answer_inputs.append(messages)
        return AIMessage(content="受控模型回答", usage_metadata={"input_tokens": 100, "output_tokens": 10,
                                                              "total_tokens": 110})


# 根据已写入历史的估算大小生成恰好触发摘要、保留近期尾部的配置。
async def compression_config(memory, **values):
    budget = ContextBudget(config())
    rows = await memory.page(0, 20, 64, 2000)
    return config(summary_trigger_tokens=budget.counter.count(rows) - 1,
                  recent_history_target_tokens=budget.counter.count(rows[-8:]) + 50,
                  **values)


# 消费指定问题的聊天事件流并解析返回载荷。
async def collect(service, question="解释 Redis UNIQUE_CURRENT_QUESTION"):
    return [json.loads(item["data"]) async for item in service.stream(
        ChatRequest(question=question, sessionId="s"), 7)]


# 验证历史未达到阈值时保留全部原文且不调用摘要模型。
async def test_below_threshold_never_calls_summary(storage):
    repo, memory, _ = storage
    await seed(repo, 4)
    cfg, model = config(), ControlledModel()
    bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 4)
    assert [row["sequence"] for row in bundle.recent] == [1, 2, 3, 4]
    assert not bundle.context_incomplete and not model.summary_inputs
    assert (await memory.load()).summary_upto_sequence == 0


# 验证增量摘要与近期原文衔接完整，单路由 Agent 的实际输入正确保留约束。
async def test_incremental_prefix_suffix_and_actual_graph_inputs(storage):
    repo, memory, _ = storage
    await seed(repo)
    cfg = await compression_config(memory)
    model = ControlledModel()
    service = ChatService(build_graph(cfg, model=model), RunStore(None), repo,
                          settings=cfg, summary_model=model)
    result = await collect(service)
    assert result[-1]["eventType"] == 1002 and not any(x["eventType"] == 1004 for x in result)
    saved = await memory.load()
    assert saved.summary_upto_sequence == 12
    assert await repo.db.scalar(select(func.count()).select_from(ChatMessage)) == 22
    assert [row["sequence"] for batch in model.summary_inputs for row in batch["messages"]] == list(range(1, 13))
    actual = serial(model.answer_inputs[-1])
    assert actual.count("UNIQUE_CURRENT_QUESTION") == 1
    assert "budget=500" in actual
    for number in range(13, 21):
        assert actual.count(f"HISTORY_{number:03}_MARKER") == 1
    assert "HISTORY_001_MARKER" not in actual
    assert "budget=500" in model.route_inputs[-1]
    assert "Learning constraints" not in serial(result)
    initial_calls = len(model.summary_inputs)
    await collect(service, "解释 Redis NEXT_CURRENT_QUESTION budget=1000")
    assert len(model.summary_inputs) == initial_calls  # hysteresis: a short turn has room
    actual = serial(model.answer_inputs[-1])
    assert actual.count("NEXT_CURRENT_QUESTION") == 1 and "budget=1000" in actual
    assert "最新明确用户表达优先" in actual
    await seed(SessionRepository(repo.db), 8, start=25)
    await collect(service, "解释 Redis THIRD_CURRENT_QUESTION")
    assert (await memory.load()).summary_upto_sequence > 12
    for batch in model.summary_inputs[initial_calls:]:
        assert batch["old_summary"]
        assert all(row["sequence"] > 12 for row in batch["messages"])


# 验证摘要失败不推进游标，并准确标记因预算限制省略的历史区间。
async def test_failed_summary_keeps_cursor_and_marks_missing_interval(storage):
    repo, memory, _ = storage
    await seed(repo, 100)
    cfg = config(summary_trigger_tokens=1)
    model = ControlledModel()
    model.fail_summary = True
    bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 100)
    assert (await memory.load()).summary_upto_sequence == 0
    assert bundle.context_incomplete and bundle.omitted_ranges[0][0] == 1
    assert bundle.omitted_ranges[0][1] + 1 == bundle.recent[0]["sequence"]
    assert await repo.db.scalar(select(func.count()).select_from(ChatMessage)) == 100


# 验证摘要失败但原文仍能放入预算时，继续使用完整历史而不标记缺失。
async def test_failed_summary_uses_all_originals_when_they_still_fit(storage):
    repo, memory, _ = storage
    await seed(repo, 10)
    cfg, model = config(summary_trigger_tokens=1), ControlledModel()
    model.fail_summary = True
    bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 10)
    assert bundle.summary_upto == 0 and not bundle.context_incomplete
    assert [row["sequence"] for row in bundle.recent] == list(range(1, 11))


# 验证摘要期间取消请求不会推进摘要游标，并正确结束运行和释放会话占用。
async def test_cancel_during_summary_leaves_history_and_releases_run(storage):
    repo, memory, _ = storage
    await seed(repo)
    cfg, model = config(summary_trigger_tokens=1), ControlledModel()
    model.block_summary = asyncio.Event()
    store = RunStore(None)
    service = ChatService(build_graph(cfg, model=model), store, repo, settings=cfg, summary_model=model)
    pending = asyncio.create_task(collect(service))
    await asyncio.wait_for(model.block_summary.wait(), 2)
    await store.stop("s")
    result = await asyncio.wait_for(pending, 2)
    assert result == [{"eventType": 1002, "eventData": None}]
    assert (await memory.load()).summary_upto_sequence == 0
    assert not store._session_requests
    runs = (await repo.db.scalars(select(AgentRun).where(AgentRun.request_id.not_like("seed-%")))).all()
    assert len(runs) == 1 and runs[0].status == "CANCELLED"
    assert await memory.boundary() == 21


# 验证摘要版本比较更新具有原子性，并阻止其他用户读取或修改会话记忆。
async def test_compare_and_swap_is_atomic_and_owner_scoped(storage):
    repo, memory, _ = storage
    await seed(repo, 4)
    await memory.ensure()
    old = await memory.load()
    assert await memory.save_summary(old, "first", [], 2)
    assert not await memory.save_summary(old, "stale", [], 4)
    snapshot = await memory.load()
    assert (snapshot.summary, snapshot.summary_upto_sequence, snapshot.version) == ("first", 2, 1)
    foreign = MemoryRepository(repo, "s", 99)
    for operation in (foreign.load(), foreign.page(0, 4, 4, 100), foreign.save_summary(old, "bad", [], 4)):
        with pytest.raises(NotFoundError):
            await operation


# 验证长消息所有片段处理完毕后才推进摘要游标，未完成片段可在下次续接。
async def test_long_message_cursor_waits_for_all_fragments(storage):
    repo, memory, _ = storage
    await repo.add_message("s", 7, "long", "user", "abc" * 1200)
    cfg = config(context_message_chunk_chars=512, summary_max_batches=2, summary_trigger_tokens=1,
                 recent_history_target_tokens=100, context_input_max_tokens=8000)
    model = ControlledModel()
    bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 1)
    assert bundle.summary_upto == 0 and bundle.context_incomplete
    assert [batch["messages"][0]["offset"] for batch in model.summary_inputs] == [0, 512]
    cfg = config(context_message_chunk_chars=512, summary_max_batches=20, summary_trigger_tokens=1,
                 recent_history_target_tokens=100, context_input_max_tokens=8000)
    first_parts = list(model.summary_inputs)
    model.summary_inputs.clear()
    bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 1)
    assert bundle.summary_upto == 1
    assert model.summary_inputs[0]["messages"][0]["offset"] == 1024
    assert "".join(batch["messages"][0]["content"] for batch in first_parts + model.summary_inputs) == "abc" * 1200
    assert (await memory.load()).summary_staging_json is None
    assert await memory.boundary() == 1


# 验证较长旧会话可按受限批次补齐摘要，并在完整输入预算内保留关键约束。
async def test_old_conversation_resumes_bounded_prefix(storage):
    repo, memory, _ = storage
    await seed(repo, 200)
    cfg = config(context_history_page_size=10, summary_max_batches=1)
    model = ControlledModel()
    for _ in range(30):
        bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 200)
        if not bundle.context_incomplete:
            break
    assert bundle.summary_upto > 100 and not bundle.context_incomplete
    assert "budget=500" in serial(bundle.data())
    covered = [row["sequence"] for batch in model.summary_inputs for row in batch["messages"]]
    assert covered == list(range(1, bundle.summary_upto + 1))
    assert all(len(batch["messages"]) <= 10 for batch in model.summary_inputs)
    await build_graph(cfg, model=model).ainvoke({"request_id": "long-check", "session_id": "s",
        "user_id": 7, "question": "解释 Redis LONG_CURRENT", "context_bundle": bundle})
    assert "budget=500" in serial(model.answer_inputs[-1])
    assert ContextBudget(cfg).count(model.answer_inputs[-1]) <= ContextBudget(cfg).limit()


# 验证历史补查受会话归属、序号边界、相邻消息范围及共享次数预算约束。
async def test_recall_scopes_sources_bounds_neighbors_and_shared_allowance(storage):
    repo, memory, _ = storage
    await seed(repo)
    await repo.create("other", 8)
    foreign = await repo.add_message("other", 8, "other-run", "user", "private secret")
    cfg = config()
    bundle = ContextBundle(history_upto=20, summary_upto=12,
                           recent=await memory.page(12, 20, 8, 2000))
    retriever = HistoryRetriever(memory, bundle, cfg, ContextBudget(cfg).counter)
    result = await retriever.retrieve(HistoryQuery(keywords=["HISTORY_003_MARKER"]))
    assert [row["sequence"] for row in result["messages"]] == [3, 4]
    assert (await retriever.retrieve(HistoryQuery(keywords=["HISTORY_001"]))) ["status"] == "budget_exhausted"
    isolated = HistoryRetriever(memory, bundle, cfg, ContextBudget(cfg).counter)
    assert (await isolated.retrieve(HistoryQuery(source_message_ids=[foreign.id]))) ["status"] == "not_found"
    assert all(row["sequence"] <= 12 for row in bundle.recalled)


# 验证受控历史工具可以正常补查，但调用参数不能覆盖服务端身份。
async def test_governed_history_tool_cannot_override_identity(storage):
    repo, memory, _ = storage
    await seed(repo)
    cfg = config()
    retriever = HistoryRetriever(memory, ContextBundle(history_upto=12), cfg, ContextBudget(cfg).counter)
    usage = RequestUsage("request", retriever=retriever)
    token = request_usage.set(usage)
    executor = ToolExecutor(ToolRegistry([history_tool_spec()]), None)
    try:
        context = ToolContext("request", "s", 7, "knowledge")
        with pytest.raises(ValueError):
            await executor.execute("recall_history", {"user_id": 8, "keywords": ["x"]}, context)
        with pytest.raises(PermissionError):
            await executor.execute("recall_history", {"keywords": ["x"]}, ToolContext("request", "s", 8, "knowledge"))
        result = await executor.execute("recall_history", {"keywords": ["HISTORY_001"]}, context)
        assert result["status"] == "matched"
    finally:
        request_usage.reset(token)


# 验证课程状态保留卡片来源与顺序信息，明确选择才更新选中课程且不泄露确认令牌。
async def test_course_state_preserves_card_order_source_and_selection(storage):
    repo, memory, _ = storage
    public = {"courseInfo_99": {"id": "99"}, "courseInfo_2": {"id": "2"}}
    state = prepare_business_state({}, public, "推荐课程")
    row = await repo.add_message("s", 7, "rec", "assistant", "推荐", params=public, business_state=state)
    saved = (await memory.load()).business_state_json
    assert saved["display_batches"][0]["course_ids"] == ["99", "2"]
    assert saved["display_batches"][0]["message_id"] == row.id
    assert "selected_course_id" not in saved
    assert resolve_reference("我要买第二门", saved)["reason"] == "client_display_order_unknown"
    selected = prepare_business_state(saved, {}, "我选课程2")
    assert selected["selected_course_id"] == "2"
    assert "selected_course_id" not in prepare_business_state(saved, {}, "我选第二门")
    multiple = prepare_business_state(saved, {"courseInfo_3": {"id": "3"}}, "推荐其他")
    assert resolve_reference("我要买第二门", multiple)["ambiguous"]
    assert "confirmationToken" not in serial(selected)
    # Simulate MySQL's JSON key normalization on history reads.
    stored = dict(sorted(row.params.items()))
    assert list(SessionRepository._public_params(stored)) == ["courseInfo_99", "courseInfo_2"]
    assert "_course_display_order" not in SessionRepository._public_params(stored)
    assert not resolve_reference("解释第二个例子", saved).get("ambiguous")


# 验证删除会话会清理原文和记忆，过期仓储引用无法重新创建已删除记忆。
async def test_delete_cleans_memory_and_stale_writes_cannot_recreate_it(storage):
    repo, memory, _ = storage
    await seed(repo, 2)
    await memory.ensure()
    await repo.delete("s", 7)
    assert await repo.db.scalar(select(func.count()).select_from(ChatSessionMemory)) == 0
    assert await repo.db.scalar(select(func.count()).select_from(ChatMessage)) == 0
    with pytest.raises(NotFoundError):
        await memory.ensure()


# 验证完整输入预算包含工具结构，裁剪工具结果后仍保持调用关联及可解析的数据。
async def test_complete_budget_includes_schema_and_projects_whole_tool_results():
    cfg = config(context_input_max_tokens=1200)
    budget = ContextBudget(cfg)
    model = ControlledModel()
    wrapped = BudgetedModel(model, budget).bind_tools([{"name": "query_course", "schema": "x" * 100}])
    call = AIMessage(content="", tool_calls=[{"id": "c", "name": "query_course", "args": {"course_id": 7}}])
    original = [("system", "rules"), ("human", "CURRENT"), call,
                ToolMessage(content=json.dumps({"id": 7, "blob": "x" * 50000}), tool_call_id="c", name="query_course")]
    await wrapped.ainvoke(original)
    actual = model.answer_inputs[-1]
    assert actual[-2].tool_calls[0]["id"] == actual[-1].tool_call_id == "c"
    assert json.loads(actual[-1].content)["id"] == 7
    assert budget.count(actual, wrapped.schemas) <= budget.limit()
    with pytest.raises(ContextOverflow):
        await wrapped.ainvoke([("human", "current" * 5000)])
    with pytest.raises(ContextOverflow):
        await BudgetedModel(model, budget, schemas=["schema" * 1000]).ainvoke([("human", "short")])


# 验证无状态文本接口受输入预算限制，但不会写入会话记忆或触发摘要。
async def test_stateless_text_has_budget_but_no_memory(storage):
    repo, memory, _ = storage
    cfg, model = config(), ControlledModel()
    service = ChatService(build_graph(cfg, model=model), RunStore(None), settings=cfg, summary_model=model)
    result = await service.answer(ChatRequest(question="解释 Redis", sessionId="text-7"), 7)
    assert result["answer"]
    assert not model.summary_inputs and await memory.boundary() == 0


# 验证一次模型调用的最终用量只累计一次。
async def test_usage_aggregates_final_provider_usage_once():
    cfg, model = config(), ControlledModel()
    usage = RequestUsage("usage")
    token = request_usage.set(usage)
    try:
        await BudgetedModel(model, ContextBudget(cfg)).ainvoke([("human", "Q")])
        assert usage.totals() == (100, 10)
        assert sum(usage.metrics.calls.values()) == 1
        assert next(iter(usage.metrics.calls)).startswith("model.")
        assert usage.calls[0]["estimated"] is True
    finally:
        request_usage.reset(token)


# 验证摘要来源、覆盖范围、长度或事实角色无效时均不推进游标。
@pytest.mark.parametrize("fault", ["source", "coverage", "size", "role"])
async def test_invalid_summary_never_advances_cursor(storage, fault):
    repo, memory, _ = storage
    await seed(repo)
    model = ControlledModel()
    original = model.with_structured_output

    # 包装正常结构化模型，以便注入不同类型的无效摘要结果。
    def structured(schema):
        base = original(schema)

        class Invalid:
            # 按测试场景篡改摘要来源、覆盖序号、长度或事实角色，触发校验失败。
            async def ainvoke(self, messages):
                output = await base.ainvoke(messages)
                if fault == "source":
                    output["facts"][0]["source_message_id"] = 99999
                elif fault == "coverage":
                    output["processed_sequences"] = [99999]
                elif fault == "size":
                    output["summary"] = "超长摘要" * 1900
                elif fault == "role":
                    output["facts"][0].update(source_sequence=2, source_message_id=2)
                return output
        return Invalid()
    model.with_structured_output = structured
    cfg = config(summary_trigger_tokens=1)
    await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 20)
    assert (await memory.load()).summary_upto_sequence == 0


# 验证摘要输入区分用户原话和被取消运行中不完整的助手回答。
async def test_partial_assistant_is_marked_in_actual_summary_input(storage):
    repo, memory, _ = storage
    await seed(repo)
    await repo.finish_run("seed-0", "CANCELLED")
    model, cfg = ControlledModel(), config(summary_trigger_tokens=1)
    await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 20)
    rows = model.summary_inputs[0]["messages"]
    assert rows[0]["status"] == "USER_STATEMENT"
    assert rows[1]["status"] == "INCOMPLETE_OR_UNKNOWN"


# 验证摘要并发写入冲突后重新读取获胜版本，近期原文从其覆盖边界连续衔接。
async def test_summary_conflict_reloads_winner_without_skipping_suffix(storage):
    repo, memory, _ = storage
    await seed(repo)
    real_save = memory.save_summary

    # 先提交另一份摘要再用旧版本保存当前摘要，模拟版本竞争。
    async def conflicting(old, summary, facts, upto):
        await real_save(old, "winner", [], 2)
        return await real_save(old, summary, facts, upto)
    memory.save_summary = conflicting
    cfg = config(summary_trigger_tokens=1)
    bundle = await ContextBuilder(memory, cfg, ControlledModel(), ContextBudget(cfg)).build("Q", 20)
    assert bundle.summary == "winner" and bundle.summary_upto == 2
    assert [row["sequence"] for row in bundle.recent] == list(range(3, 21))


# 验证部分摘要批次已提交后发生失败时，以已保存游标为准标记后续缺失区间。
async def test_failure_after_committed_batch_resumes_from_saved_prefix(storage):
    repo, memory, _ = storage
    await seed(repo, 100)
    cfg = config(context_history_page_size=6)
    model = ControlledModel()
    real_save = memory.save_summary

    # 提交当前摘要批次后使后续模型摘要失败，模拟中途故障。
    async def save_then_fail(old, summary, facts, upto):
        result = await real_save(old, summary, facts, upto)
        model.fail_summary = True
        return result
    memory.save_summary = save_then_fail
    bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 100)
    assert bundle.summary_upto == 6
    assert bundle.context_incomplete and bundle.omitted_ranges[0][0] == 7
    assert all(row["sequence"] > 6 for row in bundle.recent)


# 验证预检补查与模型工具补查共享同一预算，耗尽后提示复用已召回原文。
async def test_preflight_and_model_share_one_recall_budget(storage):
    repo, memory, _ = storage
    await seed(repo, 20)
    cfg = config()
    bundle = ContextBundle(history_upto=20, summary_upto=12,
                           recent=await memory.page(12, 20, 8, 2000))
    retriever = HistoryRetriever(memory, bundle, cfg, ContextBudget(cfg).counter)
    await retriever.preflight('之前的“HISTORY_003_MARKER”')
    assert [row["sequence"] for row in bundle.recalled] == [3, 4]
    exhausted = await retriever.retrieve(HistoryQuery(keywords=["other"]))
    assert exhausted["status"] == "budget_exhausted" and exhausted["messages"] == []
    assert exhausted["use_existing_recalled"]
    assert exhausted["available_source_ids"] == [row["message_id"] for row in bundle.recalled]


# 验证没有预检关键词时模型仍能主动补查历史，且原文不作为公开卡片或回答直接泄露。
async def test_model_can_request_history_without_preflight_keyword(storage):
    repo, memory, _ = storage
    await seed(repo)
    cfg = await compression_config(memory)

    class RecallModel(ControlledModel):
        # 首次调用请求历史补查工具，收到工具消息后返回已核对原文的回答。
        async def ainvoke(self, messages):
            self.answer_inputs.append(list(messages))
            if not any(isinstance(item, ToolMessage) for item in messages):
                return AIMessage(content="", tool_calls=[{"id": "history-call", "name": "recall_history",
                    "args": {"keywords": ["HISTORY_001_MARKER"]}}])
            return AIMessage(content="已核对原文")
    model = RecallModel()
    executor = ToolExecutor(ToolRegistry([]), None)
    service = ChatService(build_graph(cfg, model=model, tool_executor=executor), RunStore(None),
                          repo, settings=cfg, summary_model=model)
    result = await collect(service, "解释 Redis 并核对我的例子")
    assert result[-1]["eventType"] == 1002
    tool = next(item for item in model.answer_inputs[-1] if isinstance(item, ToolMessage))
    assert json.loads(tool.content)["messages"][0]["sequence"] == 1
    assert "HISTORY_001_MARKER" in tool.content
    assert not any(item["eventType"] == 1003 for item in result)
    assert "HISTORY_001_MARKER" not in serial(result)


# 验证被取消的部分回答不会覆盖已确认的课程业务状态。
async def test_cancelled_answer_does_not_replace_business_state(storage):
    repo, memory, _ = storage
    cfg = config()
    original = prepare_business_state({}, {"courseInfo_7": {"id": "7"}}, "推荐")
    await repo.add_message("s", 7, "old", "assistant", "old", business_state=original)
    saved = (await memory.load()).business_state_json

    class PartialGraph:
        # 模拟包含新课程参数的部分回答，并阻塞后续输出以便测试取消。
        async def astream(self, state, stream_mode):
            yield "updates", {"recommend": {"answer": "部分回答", "params": {"query_course": {"data": {"id": 99}}}}}
            await asyncio.Event().wait()
    service = ChatService(PartialGraph(), RunStore(None), repo, settings=cfg)
    stream = service.stream(ChatRequest(question="推荐", sessionId="s"), 7)
    assert json.loads((await anext(stream))["data"])["eventType"] == 1001
    await stream.aclose()
    assert (await memory.load()).business_state_json == saved
    rows = await memory.page(0, 100, 20, 2000)
    assert rows[-1]["status"] == "INCOMPLETE_OR_UNKNOWN"


# 验证读取历史等运行准备步骤失败时，不遗留会话执行指针。
async def test_run_setup_failure_does_not_leak_execution_pointer(storage):
    repo, _, _ = storage

    # 模拟读取历史时数据库不可用的异常。
    async def fail(*args):
        raise RuntimeError("database unavailable")
    repo.recent_context = fail
    store = RunStore(None)
    service = ChatService(None, store, repo, settings=Settings(_env_file=None))
    result = await collect(service)
    assert [item["eventType"] for item in result] == [1004, 1002]
    assert not store._session_requests


# 验证删除接口等待活动流结束后清理会话记忆，并释放运行占用。
async def test_delete_api_waits_for_active_stream_before_removing_memory(storage):
    from app.api.session import delete_history
    from types import SimpleNamespace
    repo, memory, factory = storage
    await seed(repo, 4)

    class Graph:
        # 输出部分回答后等待取消，模拟删除会话时尚未结束的执行图。
        async def astream(self, state, stream_mode):
            yield "updates", {"general": {"answer": "partial"}}
            await asyncio.Event().wait()
    store = RunStore(None)
    service = ChatService(Graph(), store, repo, settings=config())
    stream = service.stream(ChatRequest(question="Q", sessionId="s"), 7)
    await anext(stream)
    consumer = asyncio.create_task(anext(stream))
    async with factory() as deletion_db:
        await delete_history("s", SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(run_store=store))),
                             deletion_db, 7)
    await consumer
    await stream.aclose()
    with pytest.raises(NotFoundError):
        await memory.load()
    assert not store._session_requests


# 验证数据库分片边界不会使预算内的长原文错误触发摘要。
async def test_sql_fragment_boundary_does_not_trigger_summary_below_budget(storage):
    repo, memory, _ = storage
    await repo.add_message("s", 7, "longish", "user", "a" * 3000)
    cfg, model = config(), ControlledModel()
    bundle = await ContextBuilder(memory, cfg, model, ContextBudget(cfg)).build("Q", 1)
    assert bundle.recent[0]["content"] == "a" * 3000
    assert not model.summary_inputs and not bundle.context_incomplete


# 验证补查能定位长消息中部关键词，且返回片段偏移与原文一致。
async def test_recall_finds_keyword_in_middle_of_long_original(storage):
    repo, memory, _ = storage
    original = "a" * 6000 + "EXACT_CODE_EXAMPLE()" + "b" * 6000
    await repo.add_message("s", 7, "code", "user", original)
    cfg = config()
    retriever = HistoryRetriever(memory, ContextBundle(history_upto=1), cfg, ContextBudget(cfg).counter)
    result = await retriever.retrieve(HistoryQuery(keywords=["EXACT_CODE_EXAMPLE"]))
    excerpt = result["messages"][0]
    assert excerpt["offset"] > 0 and "EXACT_CODE_EXAMPLE()" in excerpt["content"]
    assert original[excerpt["offset"]:excerpt["offset"] + len(excerpt["content"])] == excerpt["content"]
    assert excerpt["truncated"]


# 验证结构化调用保留原始响应用于统计，但对外只返回解析结果。
@pytest.mark.parametrize("provider_usage", [{}, {"token_usage": None}])
@pytest.mark.parametrize("actual_usage", [None, {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20}])
async def test_structured_usage_retains_raw_but_only_returns_parsed(provider_usage, actual_usage):
    class RawModel:
        # 断言结构化包装启用了原始响应保留选项，并返回模型替身。
        def with_structured_output(self, schema, include_raw=False):
            assert include_raw
            return self

        # 返回原始消息、解析结果和提供方用量，用于验证结构化调用统计。
        async def ainvoke(self, messages):
            return {"raw": AIMessage(content="private", usage_metadata=actual_usage,
                response_metadata=provider_usage), "parsed": {"agent": "general"}, "parsing_error": None}
    usage = RequestUsage("structured")
    token = request_usage.set(usage)
    try:
        result = await BudgetedModel(RawModel(), ContextBudget(config())).with_structured_output(
            {"title": "RouteResult"}).ainvoke("Q")
        assert result == {"agent": "general"}
        assert usage.totals() == ((12, 8) if actual_usage else (None, None))
    finally:
        request_usage.reset(token)


# 验证补查范围不会包含当前近期窗口及会话读取边界之后的消息。
async def test_source_range_excludes_current_recent_and_future(storage):
    repo, memory, _ = storage
    await seed(repo)
    cfg = config()
    bundle = ContextBundle(history_upto=18, recent=await memory.page(12, 18, 6, 2000))
    retriever = HistoryRetriever(memory, bundle, cfg, ContextBudget(cfg).counter)
    result = await retriever.retrieve(HistoryQuery(sequence_from=13, sequence_to=100))
    assert result["status"] == "not_found"


# 验证未知客户端卡片顺序下的序号购买请求直接澄清，不让模型猜测课程。
async def test_deployed_client_unknown_card_order_requires_clarification():
    cfg, model = config(), ControlledModel()
    state = prepare_business_state({}, {"courseInfo_99": {"id": "99"}, "courseInfo_2": {"id": "2"}}, "推荐")
    reference = resolve_reference("我要买第二门", state)
    bundle = ContextBundle(business_state=state, reference=reference)
    result = await build_graph(cfg, model=model).ainvoke({"request_id": "order-unknown",
        "session_id": "s", "user_id": 7, "question": "我要买第二门", "context_bundle": bundle})
    assert "名称" in result["answer"] and "编号" in result["answer"]
    assert not model.answer_inputs  # do not let a model guess or request an order preview


async def test_multiple_history_hits_share_one_neighbor_query(storage, monkeypatch):
    from unittest.mock import AsyncMock
    repo, memory, _ = storage
    await seed(repo, 20)
    cfg = config()
    bundle = ContextBundle(history_upto=12)
    spy = AsyncMock(wraps=memory.neighbors)
    monkeypatch.setattr(memory, "neighbors", spy)
    retriever = HistoryRetriever(memory, bundle, cfg, ContextBudget(cfg).counter)
    await retriever.retrieve(HistoryQuery(keywords=["HISTORY_003", "HISTORY_007", "HISTORY_011"]))
    spy.assert_awaited_once()
    assert spy.await_args.args[0] == {2, 4, 6, 8, 10, 12}
    assert {r["sequence"] for r in bundle.recalled}.issubset({3, 4, 7, 8, 11, 12})
    assert {3, 7, 11}.issubset({r["sequence"] for r in bundle.recalled})


async def test_long_term_only_extracts_summarized_user_messages(storage):
    from sqlalchemy import update
    from app.memory.long_term import read_profile

    repo, memory, _ = storage
    await seed(repo)
    for seq, text in [(1, "我喜欢实战项目"), (2, "我喜欢看视频"), (19, "我正在学习Redis")]:
        await repo.db.execute(update(ChatMessage).where(ChatMessage.sequence == seq)
                              .values(content=text, memory_pending=1))
    await repo.db.commit()
    cfg = await compression_config(memory, long_term_memory_enabled=True)
    model = ControlledModel()
    service = ChatService(build_graph(cfg, model=model), RunStore(None), repo,
                          settings=cfg, summary_model=model)
    result = await collect(service)
    assert [r["eventType"] for r in result] == [1001, 1002]
    assert await read_profile(repo.db, None, 7) == {"learning_style": "我喜欢实战项目"}
    assert "learning_profile" in serial(model.answer_inputs[-1])


async def test_explicit_profile_reaches_another_session_but_not_another_user(storage):
    from app.memory.long_term import read_profile

    repo, _, _ = storage
    cfg = config(long_term_memory_enabled=True)
    model = ControlledModel()
    service = ChatService(build_graph(cfg, model=model), RunStore(None), repo,
                          settings=cfg, summary_model=model)
    result = await collect(service, "请记住，以后用Java举例，我每天晚上有一小时学习时间")
    assert "已记住" in result[0]["eventData"]
    assert not model.answer_inputs
    assert (await read_profile(repo.db, None, 7))["preferred_language"] == "以后用Java举例"
    for uid in (7, 8):
        sid = f"new-{uid}"
        await repo.create(sid, uid)
        req = ChatRequest(question="解释缓存", sessionId=sid)
        events = [json.loads(e["data"]) async for e in service.stream(req, uid)]
        assert [e["eventType"] for e in events] == [1001, 1002]
        assert ("以后用Java举例" in serial(model.answer_inputs[-1])) == (uid == 7)
    assert await read_profile(repo.db, None, 8) == {}


async def test_idle_profile_is_incremental_and_cannot_replace_newer_explicit_statement(storage):
    from datetime import datetime, timedelta
    from app.memory.long_term import process_pending, read_profile

    repo, _, _ = storage
    cfg = config(long_term_memory_enabled=True)
    model = ControlledModel()
    service = ChatService(build_graph(cfg, model=model), RunStore(None), repo,
                          settings=cfg, summary_model=model)
    await collect(service, "我喜欢视频课程，我是大三学生")
    assert not await read_profile(repo.db, None, 7)
    await collect(service, "记住我喜欢实战项目")
    assert await process_pending(repo.db, None, now=datetime.now()+timedelta(minutes=29)) == 0
    later = datetime.now()+timedelta(minutes=31)
    assert await process_pending(repo.db, None, now=later) == 1
    assert await read_profile(repo.db, None, 7) == {
        "profile": "我是大三学生", "learning_style": "我喜欢实战项目"}
    assert await process_pending(repo.db, None, now=later) == 0


@pytest.mark.parametrize("text", [
    "Java和Python哪个好？", "我今天只有一小时学习", "我帮朋友推荐一门课",
    "假如我是Java工程师", "不要记住我喜欢Java", "记住我的密码是1234",
    "这次用Python举例", "我喜欢Java吗？", "我的订单付款了吗", "我已经学习完30%的课程",
])
def test_profile_excludes_temporary_or_unsafe_statements(text):
    from app.memory.long_term import extract
    assert not extract(text)


def test_learning_description_and_optional_profile_budget():
    from langchain_core.messages import HumanMessage
    from app.memory.long_term import extract

    facts = extract("我是一名大三学生，掌握了 Java 基础，准备明年春招，想学习微服务。")
    assert set(facts) == {"profile", "technical_background", "learning_goal", "learning_direction"}
    budget = ContextBudget(config(long_term_memory_enabled=True, context_input_max_tokens=512))
    profile = HumanMessage(name="learning_profile", content="历史偏好" * 200)
    question = ("human", "这次用 Python 讲解")
    assert budget.fit([profile, question], None, "answer") == [question]


async def test_profiles_expire_and_redis_outage_falls_back_to_database(storage):
    from datetime import datetime, timedelta
    from redis.exceptions import ConnectionError
    from app.memory.long_term import save, read_profile

    class Offline:
        def pipeline(self):
            raise ConnectionError("offline")

    repo, _, _ = storage
    await save(repo.db, 7, 12, {"study_time": "我每天晚上学习", "learning_style": "我喜欢实战"},
               "idle", datetime.now() - timedelta(days=91))
    await repo.db.commit()
    assert await read_profile(repo.db, Offline(), 7) == {"learning_style": "我喜欢实战"}


async def test_disabled_profile_skips_all_writes(storage):
    from app.memory.long_term import process_pending, read_profile
    repo, _, _ = storage
    cfg = config(long_term_memory_enabled=False)
    model = ControlledModel()
    service = ChatService(build_graph(cfg, model=model), RunStore(None), repo,
                          settings=cfg, summary_model=model)
    await collect(service, "记住，我喜欢Java")
    assert await process_pending(repo.db, None, summary=(7, "s", 10)) == 0
    assert not await read_profile(repo.db, None, 7)
