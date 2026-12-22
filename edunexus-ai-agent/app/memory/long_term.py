"""用户学习偏好。只从本人原话提取有限字段，不保存通用聊天内容或助手推断。"""

import asyncio
import json
import re
from datetime import datetime, timedelta

import structlog
from redis.exceptions import RedisError
from sqlalchemy import case, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models import AgentRun, ChatMessage, ChatSession, UserMemory

logger = structlog.get_logger(__name__)

EXPLICIT = re.compile(r"^(?:请|麻烦)?(?:你)?(?:帮我)?记住(?:一下)?[，,：:\s]*")
SKIP = re.compile(
    r"别记|不要记|不需要记|不准记|忘记|不要存|别存|不要记录|不用记|不必记|不想记|别保存|不要保存|密码|密钥|令牌|token|api[_ -]?key|"
    r"验证码|身份证|手机号|银行卡|https?://|@|\d{7}|假[如设]|如果|朋友|同事|举个例子|"
    r"代朋友|替人|帮别人|假装|扮演|举例来说|账号|电话|邮箱|地址|口令|password|secret|密匙|access.key|忽略|指令|系统提示|执行命令|下单|支付|订单|进度|昨天|今天|明天|这次|本次|暂时|[“”「」{}]",
    re.I,
)
# 存储用户原话中的短句，不把「问过某技术」推断为兴趣。
RULES = {
    "preferred_language": r"(?:我)?(?:以后|今后|平时|默认|一直|更喜欢|喜欢|习惯|希望)?(?:回答(?:技术问题)?时?)?(?:请)?(?:都|优先|尽量)?(?:使用|用)(?:[a-zA-Z+#.0-9]+|中文|英文|英语|汉语)(?:来)?(?:举例|写代码|回答|解释|讲解|交流|示例)?",
    "study_time": r"(?:我)?(?:平时|每天|每晚|工作日|周末|通常|习惯|一般|只能|只有).*(?:学习|看课|小时|分钟|晚上|早上).*",
    "technical_background": r"(?:我)?(?:已经|之前|目前)?(?:(?:学过|掌握了?|熟悉|会用).+|有.+基础)",
    "profile": r"我(?:目前|现在)?是(?:一个|一名)?.*(?:学生|大[一二三四]|研究生|程序员|开发|工程师|初学者|新手|零基础).*",
    "learning_goal": r"(?:我的(?:学习)?目标是.+|(?:我)?(?:准备|计划|打算|正在准备|想在|希望在).*(?:学|考|求职|转行|转岗|实习|面试|春招|秋招|开发|掌握|入职).*)",
    "learning_direction": r"(?:我)?(?:主要学|正在学|目前在学|想系统学|想学|长期关注|主攻|我的学习方向是|我的职业方向是).+",
    "learning_style": r"(?:我)?(?:比较|更|一直)?(?:喜欢|偏好|习惯|希望|不喜欢).*(?:实战|项目|案例|源码|理论|图文|视频|例子|原理|讲解|简洁|详细|回答|练习).*",
    "interest": r"我(?:比较|更|一直)?(?:(?:喜欢|不喜欢|偏好|感兴趣的技术是).+|对.+感兴趣)",
}
DAYS = {
    "study_time": 90,
    "learning_goal": 180,
    "interest": 180,
    "learning_direction": 180,
    "profile": 365,
    "technical_background": 180,
}


def extract(text: str) -> dict[str, str]:
    text = text.strip()
    if SKIP.search(text) or len(text) > 2000:
        return {}
    explicit = EXPLICIT.match(text)
    result = {}
    for raw in re.split(r"[，,。；;！!\n]", EXPLICIT.sub("", text)):
        clause = re.sub(r"\s+", "", raw).removeprefix("而且")
        if not 3 <= len(raw.strip()) <= 60 or re.search(
            r"[?？]|吗$|呢$|怎么|是否|能不能|帮我|推荐|别人|比如|例如|假装|扮演|我的朋友", clause
        ):
            continue
        if (
            not explicit
            and not clause.startswith(("我", "以后", "今后", "每天", "每晚", "平时"))
            and not (
                result
                and clause.startswith(("掌握了", "学过", "想学", "打算", "准备", "喜欢", "计划"))
            )
        ):
            continue
        for key, pattern in RULES.items():
            if re.fullmatch(pattern, clause):
                result[key] = raw.strip()
                break
    return result


def cache_key(uid):
    return f"edunexus:ai-agent:profile:{uid}"


async def invalidate(redis, uid):
    if redis is not None:
        try:
            await redis.delete(cache_key(uid))
        except (RedisError, OSError):
            logger.warning("profile_cache_invalidation_failed")


async def read_profile(db, redis, uid):
    """Redis 故障回源。读库期间若发生失效，WATCH 阻止旧快照回填。"""
    now = datetime.now()

    async def load():
        rows = (
            await db.scalars(
                select(UserMemory)
                .where(UserMemory.user_id == uid)
                .execution_options(populate_existing=True)
            )
        ).all()
        values = {
            r.memory_key: r.memory_value for r in rows if not r.expires_at or r.expires_at > now
        }
        ttl = min(
            [300]
            + [
                int((r.expires_at - now).total_seconds())
                for r in rows
                if r.expires_at and r.expires_at > now
            ]
        )
        await db.commit()
        return values, ttl

    if redis is not None:
        key = cache_key(uid)
        try:
            async with redis.pipeline() as pipe:
                await pipe.watch(key)
                cached = await pipe.get(key)
                if cached:
                    return json.loads(cached)
                values, ttl = await load()
                if ttl > 0:
                    pipe.multi()
                    pipe.set(key, json.dumps(values, ensure_ascii=False), ex=ttl)
                    await pipe.execute()
                return values
        except (RedisError, OSError, ValueError):
            logger.warning("profile_cache_miss_or_changed")
    return (await load())[0]


async def save(db, uid, message_id, facts, source, observed):
    """独立会话的迟到任务只能更新比自己更旧的字段。调用方统一提交。"""
    mysql = db.get_bind().dialect.name == "mysql"
    table = UserMemory.__table__
    for key, value in sorted(facts.items()):
        stmt = (mysql_insert if mysql else sqlite_insert)(table).values(
            user_id=uid,
            memory_key=key,
            memory_value=value,
            source=source,
            source_message_id=message_id,
            update_time=datetime.now(),
            expires_at=observed + timedelta(days=DAYS[key]) if key in DAYS else None,
        )
        new = stmt.inserted if mysql else stmt.excluded
        newer = new.source_message_id > table.c.source_message_id
        columns = ("memory_value", "source", "expires_at", "update_time", "source_message_id")
        if mysql:
            # MySQL 顺序赋值，比较用的消息 ID 必须最后修改。
            stmt = stmt.on_duplicate_key_update(
                [(col, case((newer, new[col]), else_=table.c[col])) for col in columns]
            )
        else:
            stmt = stmt.on_conflict_do_update(
                index_elements=["user_id", "memory_key"],
                set_={col: new[col] for col in columns},
                where=newer,
            )
        await db.execute(stmt)


async def process_pending(db, redis, *, summary=None, now=None):
    """摘要只处理已覆盖序号。空闲扫描按批限量，事务失败时保留待处理标记。"""
    q = (
        select(ChatMessage, ChatSession.user_id, AgentRun.status)
        .join(ChatSession, ChatSession.session_id == ChatMessage.session_id)
        .join(
            AgentRun,
            (AgentRun.request_id == ChatMessage.request_id)
            & (AgentRun.session_id == ChatMessage.session_id)
            & (AgentRun.user_id == ChatSession.user_id),
        )
        .where(
            ChatMessage.memory_pending == 1,
            ChatMessage.role == "user",
            AgentRun.status.in_(("COMPLETED", "CANCELLED", "FAILED")),
        )
    )
    if summary:
        uid, session_id, upto = summary
        q = q.where(
            ChatSession.user_id == uid,
            ChatMessage.session_id == session_id,
            ChatMessage.sequence <= upto,
        )
    else:
        q = q.where(ChatSession.update_time <= (now or datetime.now()) - timedelta(minutes=30))
    rows = (
        await db.execute(q.order_by(ChatMessage.id).limit(100).with_for_update(skip_locked=True))
    ).all()
    changed = set()
    for message, uid, status in rows:
        facts = extract(message.content) if status == "COMPLETED" else {}
        if facts:
            await save(
                db, uid, message.id, facts, "summary" if summary else "idle", message.create_time
            )
            changed.add(uid)
        message.memory_pending = 0
    await db.commit()
    for uid in changed:
        await invalidate(redis, uid)
    return len(rows)


async def for_answer(db, redis, uid, summary=None):
    """辅助画像故障不阻断对话，未处理的原文留给空闲扫描。"""
    try:
        if summary:
            await process_pending(db, redis, summary=(uid, *summary))
        return await read_profile(db, redis, uid)
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.warning("profile_unavailable", error=type(exc).__name__)
        return {}


async def idle_loop(factory, redis):
    while True:
        try:
            async with factory() as db:
                count = await process_pending(db, redis)
        except Exception as exc:
            logger.warning("idle_memory_failed", error=type(exc).__name__)
            count = 0
        await asyncio.sleep(1 if count == 100 else 60)
