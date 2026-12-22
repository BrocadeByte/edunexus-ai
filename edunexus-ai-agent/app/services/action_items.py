from datetime import datetime
from math import ceil
from typing import Any

EXPIRING_SOON_DAYS = 7

SOURCE_META = {
    "lessons": "GET /lessons/page",
    "currentLesson": "GET /lessons/now",
    "learningPlans": "GET /lessons/plans",
    "todayPoints": "GET /points/today",
    "pendingOrders": "GET /orders/page",
    "unusedCoupons": "GET /user-coupons/page",
}

SOURCE_LABELS = {
    "lessons": "课表",
    "currentLesson": "最近学习课程",
    "learningPlans": "学习计划",
    "todayPoints": "今日积分",
    "pendingOrders": "待支付订单",
    "unusedCoupons": "未使用优惠券",
}


def build_action_items(
    sources: dict[str, Any],
    unavailable_sources: list[dict[str, str]],
    *,
    max_items: int = 5,
    now: datetime | None = None,
) -> dict[str, Any]:
    """基于真实下游快照确定性生成当前用户待办，不由模型补造业务事实。"""
    now = now or datetime.now()
    max_items = min(5, max(3, max_items))
    candidates: list[dict[str, Any]] = []
    candidates.extend(_course_candidates(sources, now))
    candidates.extend(_order_candidates(sources))
    candidates.extend(_coupon_candidates(sources, now))
    points_candidate = _points_candidate(sources)
    if points_candidate:
        candidates.append(points_candidate)

    candidates.sort(key=lambda item: (-item.pop("_score"), item["id"]))
    selected = candidates[:max_items]
    status = "partial" if unavailable_sources else ("ok" if selected else "empty")
    if unavailable_sources:
        message = "部分数据源暂时不可用，已返回其余真实数据生成的待办"
    elif selected:
        message = "今日待办已根据最新业务数据生成"
    else:
        message = "当前没有需要优先处理的待办"
    return {
        "status": status,
        "message": message,
        "items": selected,
        "summary": {
            "candidateCount": len(candidates),
            "returnedCount": len(selected),
            "unavailableSourceCount": len(unavailable_sources),
        },
        "unavailableSources": unavailable_sources,
    }


def render_action_items_markdown(result: dict[str, Any]) -> str:
    """将待办结果确定性渲染为前端可直接展示的 Markdown。"""
    items = _dict_list(result.get("items"))
    if not items:
        blocks = [str(result.get("message") or "当前没有需要优先处理的待办")]
        unavailable_text = _unavailable_sources_text(result)
        if unavailable_text:
            blocks.append(unavailable_text)
        return "\n\n".join(blocks)

    priority_labels = {"URGENT": "紧急", "HIGH": "高", "MEDIUM": "中"}
    blocks = ["今天建议你优先处理以下事项："]
    for index, item in enumerate(items, start=1):
        title = str(item.get("title") or "待办事项")
        priority = priority_labels.get(str(item.get("priority")), "中")
        reason = str(item.get("reason") or "来自最新业务数据")
        action = item.get("action") if isinstance(item.get("action"), dict) else {}
        action_text = action.get("instruction") or action.get("label") or "查看详情"
        blocks.append(
            f"{index}. **{title}**（优先级：{priority}）\n"
            f"   - 原因：{reason}\n"
            f"   - 行动：{action_text}"
        )

    unavailable_text = _unavailable_sources_text(result)
    if unavailable_text:
        blocks.append(unavailable_text)
    return "\n\n".join(blocks)


def build_expiring_coupons(
    coupons_page: dict[str, Any] | None, *, now: datetime | None = None
) -> dict[str, Any]:
    """从 Java 返回的未使用优惠券中筛选七天内到期项。"""
    now = now or datetime.now()
    items = []
    seen: set[str] = set()
    for coupon in _page_items(coupons_page):
        key = _entity_key(coupon.get("id"))
        expiry = _parse_datetime(coupon.get("termEndTime"))
        if key is None or key in seen or expiry is None:
            continue
        days = (expiry.date() - now.date()).days
        if not 0 <= days <= EXPIRING_SOON_DAYS:
            continue
        seen.add(key)
        items.append(
            {
                "couponId": coupon.get("id"),
                "name": coupon.get("name") or "优惠券",
                "termEndTime": coupon.get("termEndTime"),
                "daysUntilExpiry": days,
                "thresholdAmountFen": coupon.get("thresholdAmount"),
                "discountValue": coupon.get("discountValue"),
            }
        )
    items.sort(key=lambda item: (item["daysUntilExpiry"], str(item["couponId"])))
    return {
        "status": "ok" if items else "empty",
        "message": "已查询到临期优惠券" if items else "当前没有七天内到期的未使用优惠券",
        "items": items,
        "source": {
            "tool": "query_expiring_coupons",
            "source": "unusedCoupons",
            "endpoint": SOURCE_META["unusedCoupons"],
        },
    }


def render_pending_orders_markdown(orders_page: dict[str, Any] | None) -> str:
    """将待支付订单查询渲染为现有页面可承载的纯文本。"""
    orders = []
    seen: set[str] = set()
    for order in _page_items(orders_page):
        order_id = _positive_integer_id(order.get("id"))
        key = str(order_id) if order_id is not None else None
        if key is None or key in seen or order.get("status") != 1:
            continue
        seen.add(key)
        orders.append(order)
    if not orders:
        return "当前没有待支付订单。"

    shown = orders[:5]
    summary = f"你当前查询到 {len(orders)} 笔待支付订单"
    if len(orders) > len(shown):
        summary += f"，以下展示前 {len(shown)} 笔"
    blocks = [summary + "："]
    for index, order in enumerate(shown, start=1):
        order_id = str(order["id"])
        names = [
            str(item["courseName"])
            for item in _dict_list(order.get("details"))
            if item.get("courseName")
        ]
        course_text = "、".join(dict.fromkeys(names)) or "课程信息以订单详情为准"
        amount_text = _amount_fen_text(order.get("realAmount"))
        blocks.append(
            f"{index}. **订单 {order_id}**\n"
            f"   - 课程：{course_text}\n"
            f"   - 待支付：{amount_text}\n"
            "   - 操作：前往个人中心 > 我的订单处理"
        )
    return "\n\n".join(blocks)


def render_expiring_coupons_markdown(result: dict[str, Any]) -> str:
    """将临期优惠券结果渲染为确定性 Markdown。"""
    items = _dict_list(result.get("items"))
    if not items:
        return str(result.get("message") or "当前没有七天内到期的未使用优惠券。")
    shown = items[:5]
    summary = f"你有 {len(items)} 张优惠券将在七天内到期"
    if len(items) > len(shown):
        summary += f"，以下展示前 {len(shown)} 张"
    blocks = [summary + "："]
    for index, coupon in enumerate(shown, start=1):
        days = _non_negative_int(coupon.get("daysUntilExpiry"))
        expiry_text = "今天到期" if days == 0 else f"{days} 天后到期"
        blocks.append(
            f"{index}. **{coupon.get('name') or '优惠券'}**\n"
            f"   - 到期：{expiry_text}（{_date_text(coupon.get('termEndTime'))}）\n"
            "   - 操作：前往个人中心 > 我的优惠券查看使用条件"
        )
    return "\n\n".join(blocks)


# 合并课程临期、计划落后和最近学习信息，按课程去重生成带优先级与来源的待办候选项。
def _course_candidates(sources: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    lessons = _page_items(sources.get("lessons"))
    plans = _page_items(sources.get("learningPlans"))
    current = sources.get("currentLesson")
    current = current if isinstance(current, dict) else None
    grouped: dict[str, dict[str, Any]] = {}

    for lesson in lessons:
        key = _entity_key(lesson.get("courseId"))
        if key is None or lesson.get("status") not in {0, 1}:
            continue
        expiry = _parse_datetime(lesson.get("expireTime"))
        days = (expiry.date() - now.date()).days if expiry else None
        if days is not None and 0 <= days <= EXPIRING_SOON_DAYS:
            candidate = _course_entry(grouped, key, lesson)
            candidate["_score"] = max(candidate["_score"], 95 - days)
            candidate["_reasons"].append(
                "课程今天到期" if days == 0 else f"课程将在 {days} 天后到期"
            )
            candidate["sources"].append(
                _source(
                    "lessons",
                    {
                        "lessonId": lesson.get("id"),
                        "courseId": lesson.get("courseId"),
                        "courseName": lesson.get("courseName"),
                        "status": lesson.get("status"),
                        "expireTime": lesson.get("expireTime"),
                    },
                )
            )

    for plan in plans:
        key = _entity_key(plan.get("courseId"))
        if key is None:
            continue
        week_freq = _non_negative_int(plan.get("weekFreq"))
        learned = _non_negative_int(plan.get("weekLearnedSections"))
        expected = min(week_freq, ceil(week_freq * (now.weekday() + 1) / 7)) if week_freq else 0
        if week_freq > 0 and learned < expected:
            candidate = _course_entry(grouped, key, plan)
            candidate["_score"] = max(candidate["_score"], 80)
            candidate["_reasons"].append(
                f"本周计划进度落后，当前完成 {learned}/{week_freq} 节，今日应至少完成到 {expected} 节"
            )
            candidate["sources"].append(
                _source(
                    "learningPlans",
                    {
                        "courseId": plan.get("courseId"),
                        "courseName": plan.get("courseName"),
                        "weekFreq": week_freq,
                        "weekLearnedSections": learned,
                    },
                )
            )

    if current:
        key = _entity_key(current.get("courseId"))
        if key is not None:
            candidate = _course_entry(grouped, key, current)
            if not candidate["_reasons"]:
                candidate["_score"] = max(candidate["_score"], 60)
                section_name = current.get("latestSectionName")
                reason = "这是你最近正在学习的课程"
                if section_name:
                    reason += f"，最近学到“{section_name}”"
                candidate["_reasons"].append(reason)
            candidate["action"].update(
                {
                    "sectionName": current.get("latestSectionName"),
                    "sectionIndex": current.get("latestSectionIndex"),
                }
            )
            candidate["sources"].append(
                _source(
                    "currentLesson",
                    {
                        "courseId": current.get("courseId"),
                        "courseName": current.get("courseName"),
                        "latestSectionName": current.get("latestSectionName"),
                        "latestSectionIndex": current.get("latestSectionIndex"),
                    },
                )
            )

    result = []
    for candidate in grouped.values():
        candidate["reason"] = "；".join(dict.fromkeys(candidate.pop("_reasons")))
        candidate["sources"] = _deduplicate_sources(candidate["sources"])
        candidate["priority"] = _priority(candidate["_score"])
        result.append(candidate)
    return result


# 获取或创建指定课程的待办条目，以便多个数据源合并原因和行动信息。
def _course_entry(
    grouped: dict[str, dict[str, Any]], key: str, item: dict[str, Any]
) -> dict[str, Any]:
    name = item.get("courseName") or "当前课程"
    if key not in grouped:
        grouped[key] = {
            "_score": 0,
            "_reasons": [],
            "id": f"course:{key}",
            "type": "LEARNING",
            "priority": "MEDIUM",
            "title": f"继续学习{name}",
            "reason": "",
            "action": {
                "type": "CONTINUE_LEARNING",
                "label": "继续学习",
                "courseId": item.get("courseId"),
                "instruction": "前往个人中心 > 我的课程继续学习",
            },
            "sources": [],
        }
    return grouped[key]


# 筛选并去重有效的待支付订单，生成带订单标识和可追溯来源的处理建议。
def _order_candidates(sources: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    seen: set[str] = set()
    for order in _page_items(sources.get("pendingOrders")):
        order_id = _positive_integer_id(order.get("id"))
        key = str(order_id) if order_id is not None else None
        if key is None or key in seen or order.get("status") != 1:
            continue
        seen.add(key)
        details = _dict_list(order.get("details"))
        course_names = list(
            dict.fromkeys(
                str(detail.get("courseName"))
                for detail in details
                if detail.get("courseName")
            )
        )
        course_text = "、".join(course_names[:3])
        reason = "订单仍处于待支付状态"
        if course_text:
            reason += f"，包含课程：{course_text}"
        result.append(
            {
                "_score": 85,
                "id": f"order:{key}",
                "type": "ORDER",
                "priority": "HIGH",
                "title": "处理待支付订单",
                "reason": reason,
                "action": {
                    "type": "REVIEW_PENDING_ORDER",
                    "label": "处理订单",
                    "orderId": order_id,
                    "instruction": f"前往个人中心 > 我的订单处理（订单 ID：{key}）",
                },
                "sources": [
                    _source(
                        "pendingOrders",
                        {
                            "orderId": order.get("id"),
                            "status": order.get("status"),
                            "statusDesc": order.get("statusDesc"),
                            "createTime": order.get("createTime"),
                            "realAmountFen": order.get("realAmount"),
                            "courseNames": course_names,
                        },
                    )
                ],
            }
        )
    return result


# 筛选近期到期且未重复的优惠券，按剩余天数生成优先级和查看建议。
def _coupon_candidates(sources: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    result = []
    seen: set[str] = set()
    for coupon in _page_items(sources.get("unusedCoupons")):
        key = _entity_key(coupon.get("id"))
        expiry = _parse_datetime(coupon.get("termEndTime"))
        if key is None or key in seen or expiry is None:
            continue
        days = (expiry.date() - now.date()).days
        if not 0 <= days <= EXPIRING_SOON_DAYS:
            continue
        seen.add(key)
        name = coupon.get("name") or "优惠券"
        reason = "优惠券今天到期" if days == 0 else f"优惠券将在 {days} 天后到期"
        result.append(
            {
                "_score": 92 - days,
                "id": f"coupon:{key}",
                "type": "COUPON",
                "priority": "URGENT" if days <= 1 else "HIGH",
                "title": f"查看临期优惠券：{name}",
                "reason": reason,
                "action": {
                    "type": "REVIEW_COUPON",
                    "label": "查看适用课程",
                    "couponId": coupon.get("id"),
                    "instruction": "前往个人中心 > 我的优惠券查看使用条件",
                },
                "sources": [
                    _source(
                        "unusedCoupons",
                        {
                            "couponId": coupon.get("id"),
                            "name": coupon.get("name"),
                            "termEndTime": coupon.get("termEndTime"),
                            "thresholdAmountFen": coupon.get("thresholdAmount"),
                            "discountValue": coupon.get("discountValue"),
                        },
                    )
                ],
            }
        )
    return result


# 汇总今日尚可获取积分的项目；所有项目均已完成时不生成积分待办。
def _points_candidate(sources: dict[str, Any]) -> dict[str, Any] | None:
    point_items = _dict_list(sources.get("todayPoints"))
    incomplete = []
    seen: set[str] = set()
    for item in point_items:
        point_type = str(item.get("type") or "未命名积分项")
        if point_type in seen:
            continue
        seen.add(point_type)
        points = _non_negative_int(item.get("points"))
        maximum = _non_negative_int(item.get("maxPoints"))
        if maximum > points:
            incomplete.append(
                {
                    "type": point_type,
                    "points": points,
                    "maxPoints": maximum,
                    "remainingPoints": maximum - points,
                }
            )
    if not incomplete:
        return None
    labels = "、".join(item["type"] for item in incomplete[:3])
    return {
        "_score": 50,
        "id": "points:today",
        "type": "POINTS",
        "priority": "MEDIUM",
        "title": "完成今日积分项目",
        "reason": f"今日仍可通过{labels}获取积分",
        "action": {
            "type": "COMPLETE_POINT_TASKS",
            "label": "查看积分任务",
            "items": incomplete,
            "instruction": "前往个人中心 > 我的积分查看积分任务",
        },
        "sources": [_source("todayPoints", {"incompleteItems": incomplete})],
    }


# 为待办依据附加工具名称、数据源名称及对应接口信息。
def _source(source_name: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool": "query_my_action_items",
        "source": source_name,
        "endpoint": SOURCE_META[source_name],
        "data": data,
    }


# 按数据源名称与数据内容去重，同时保留首次出现的顺序。
def _deduplicate_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    seen = set()
    for source in sources:
        key = (source["source"], repr(source["data"]))
        if key not in seen:
            seen.add(key)
            result.append(source)
    return result


# 将待办评分转换为紧急、高或中等优先级。
def _priority(score: int) -> str:
    if score >= 90:
        return "URGENT"
    if score >= 70:
        return "HIGH"
    return "MEDIUM"


# 从分页响应的列表字段提取字典条目，结构无效时返回空列表。
def _page_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        return []
    return _dict_list(value.get("list"))


# 仅保留列表中的字典元素，过滤无效数据结构。
def _dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


# 将非空且非布尔的实体标识转换为分组用字符串。
def _entity_key(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    return str(value)


# 解析 ISO 日期时间并去掉时区信息，格式无效时返回空值。
def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


# 将输入转换为非负整数，布尔值或无法转换的值按零处理。
def _non_negative_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _positive_integer_id(value: Any) -> int | str | None:
    """保留 Java Long 字符串精度，同时拒绝空值和非数字路由参数。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return value
    return None


# 将不可用数据源去重并转换为中文提示，避免把查询失败解释为没有数据。
def _unavailable_sources_text(result: dict[str, Any]) -> str:
    unavailable = _dict_list(result.get("unavailableSources"))
    labels = [
        SOURCE_LABELS.get(str(item.get("source")), str(item.get("source")))
        for item in unavailable
        if item.get("source")
    ]
    if not labels:
        return ""
    return f"> 暂时无法读取：{'、'.join(dict.fromkeys(labels))}。以上仅展示已查询到的真实数据。"


# 将以分计价的金额格式化为人民币文本，金额无效时提示查看订单详情。
def _amount_fen_text(value: Any) -> str:
    try:
        fen = int(value)
    except (TypeError, ValueError):
        return "以订单详情为准"
    return f"¥{fen / 100:.2f}"


# 格式化优惠券到期日期，缺失或无效时提示以详情为准。
def _date_text(value: Any) -> str:
    parsed = _parse_datetime(value)
    return parsed.strftime("%Y-%m-%d") if parsed else "到期时间以优惠券详情为准"
