from datetime import datetime
from math import ceil
from typing import Any

EXPIRING_SOON_DAYS = 7
INACTIVE_DAYS = 14

SOURCE_META = {
    "lessons": "GET /lessons/page",
    "currentLesson": "GET /lessons/now",
    "learningPlans": "GET /lessons/plans",
    "todayPoints": "GET /points/today",
}

SOURCE_LABELS = {
    "lessons": "课表",
    "currentLesson": "最近学习课程",
    "learningPlans": "学习计划",
    "todayPoints": "今日积分",
}


def build_learning_overview(
    lessons_page: dict[str, Any] | None,
    current_lesson: dict[str, Any] | None,
    plans_page: dict[str, Any] | None,
    points: list[dict[str, Any]] | None,
    *,
    unavailable_sources: list[dict[str, str]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """聚合学习服务响应，并确定性识别需要用户关注的课程。"""
    now = now or datetime.now()
    lessons_page = lessons_page or {}
    plans_page = plans_page or {}
    lessons = [dict(item) for item in _dict_list(lessons_page.get("list"))]
    plans = [dict(item) for item in _dict_list(plans_page.get("list"))]
    point_items = [dict(item) for item in _dict_list(points)]
    unavailable_sources = unavailable_sources or []

    plans_by_course = {
        _course_key(plan.get("courseId")): plan
        for plan in plans
        if _course_key(plan.get("courseId")) is not None
    }
    current_course_key = _course_key((current_lesson or {}).get("courseId"))

    expiring_soon: list[dict[str, Any]] = []
    expired: list[dict[str, Any]] = []
    inactive: list[dict[str, Any]] = []
    plan_behind: list[dict[str, Any]] = []
    inactive_course_keys: set[str] = set()

    enriched_lessons = []
    for lesson in lessons:
        course_key = _course_key(lesson.get("courseId"))
        plan = plans_by_course.get(course_key)
        expiry = _parse_datetime(lesson.get("expireTime"))
        days_until_expiry = (expiry.date() - now.date()).days if expiry else None
        is_expiring_soon = (
            days_until_expiry is not None
            and 0 <= days_until_expiry <= EXPIRING_SOON_DAYS
            and lesson.get("status") != 3
        )
        if is_expiring_soon:
            expiring_soon.append(_alert_course(lesson, daysUntilExpiry=days_until_expiry))

        is_expired = (
            days_until_expiry is not None
            and days_until_expiry < 0
            and lesson.get("status") in {0, 1}
        )
        if is_expired:
            expired.append(
                _alert_course(lesson, expiredDays=abs(days_until_expiry))
            )

        enrolled_at = _parse_datetime(lesson.get("createTime"))
        enrolled_days = (
            max(0, (now.date() - enrolled_at.date()).days) if enrolled_at else None
        )
        never_started_inactive = (
            lesson.get("status") == 0
            and enrolled_days is not None
            and enrolled_days >= INACTIVE_DAYS
        )
        if never_started_inactive and course_key is not None:
            inactive.append(_alert_course(lesson, inactiveDays=enrolled_days))
            inactive_course_keys.add(course_key)

        latest_learn_time = _parse_datetime(lesson.get("latestLearnTime"))
        inactive_days = (
            max(0, (now.date() - latest_learn_time.date()).days)
            if latest_learn_time
            else None
        )
        if (
            lesson.get("status") in {0, 1}
            and inactive_days is not None
            and inactive_days >= INACTIVE_DAYS
        ):
            inactive.append(_alert_course(lesson, inactiveDays=inactive_days))
            inactive_course_keys.add(course_key)

        enriched = dict(lesson)
        enriched["daysUntilExpiry"] = days_until_expiry
        enriched["expiringSoon"] = is_expiring_soon
        enriched["expired"] = is_expired
        enriched["isCurrent"] = course_key is not None and course_key == current_course_key
        if plan:
            enriched["weeklyPlan"] = _plan_progress(plan, now)
        if enriched["isCurrent"] and current_lesson:
            enriched["latestSectionName"] = current_lesson.get("latestSectionName")
            enriched["latestSectionIndex"] = current_lesson.get("latestSectionIndex")
        enriched_lessons.append(enriched)

    enriched_plans = []
    for plan in plans:
        progress = _plan_progress(plan, now)
        enriched = {**plan, **progress}
        enriched_plans.append(enriched)
        course_key = _course_key(plan.get("courseId"))
        if progress["inactive"] and course_key not in inactive_course_keys:
            inactive.append(
                _alert_course(plan, inactiveDays=progress["inactiveDays"])
            )
        if progress["behind"]:
            plan_behind.append(
                _alert_course(
                    plan,
                    expectedSections=progress["expectedSections"],
                    weekLearnedSections=progress["weekLearnedSections"],
                )
            )

    week_finished = _non_negative_int(plans_page.get("weekFinished"))
    week_total = _non_negative_int(plans_page.get("weekTotalPlan"))
    week_completion_rate = _percentage(week_finished, week_total)
    total_points = sum(_non_negative_int(item.get("points")) for item in point_items)
    empty_states = []
    if not lessons:
        empty_states.append("当前课表为空，还没有已报名课程")
    if not plans:
        empty_states.append("本周暂无学习计划")
    if not point_items:
        empty_states.append("今日暂无积分记录")

    risks = _build_risks(lessons, expiring_soon, expired, inactive, plan_behind)
    return {
        "status": "partial" if unavailable_sources else ("empty" if not lessons else "ok"),
        "message": "；".join(empty_states) if empty_states else "学习概览查询成功",
        "summary": {
            "courseCount": _non_negative_int(lessons_page.get("total")),
            "currentCourseName": (current_lesson or {}).get("courseName"),
            "weekFinishedSections": week_finished,
            "weekPlannedSections": week_total,
            "weekCompletionRate": week_completion_rate,
            "todayPoints": total_points,
        },
        "lessons": enriched_lessons,
        "currentLesson": current_lesson,
        "weeklyPlan": {
            "weekPoints": _non_negative_int(plans_page.get("weekPoints")),
            "weekFinishedSections": week_finished,
            "weekPlannedSections": week_total,
            "completionRate": week_completion_rate,
            "plans": enriched_plans,
        },
        "todayPoints": {"total": total_points, "items": point_items},
        "alerts": {
            "expiringSoon": expiring_soon,
            "expired": expired,
            "inactive": inactive,
            "planBehind": plan_behind,
        },
        "risks": risks,
        "emptyStates": empty_states,
        "unavailableSources": unavailable_sources,
    }


def render_learning_overview_markdown(
    result: dict[str, Any], *, risks_only: bool = False
) -> str:
    """将学习概览确定性渲染为前端支持的 Markdown 文本。"""
    lessons = _dict_list(result.get("lessons"))
    risks = _dict_list(result.get("risks"))
    unavailable_text = _unavailable_sources_text(result)

    if risks_only:
        expiring = [risk for risk in risks if risk.get("riskType") == "EXPIRING_SOON"]
        if not expiring:
            blocks = (
                ["暂时无法完整判断是否有七天内到期的在学课程。"]
                if unavailable_text
                else ["当前没有七天内到期的在学课程。"]
            )
        else:
            blocks = [f"你有 {len(expiring)} 门课程将在七天内到期："]
            blocks.extend(_risk_block(index, risk) for index, risk in enumerate(expiring[:5], 1))
        if unavailable_text:
            blocks.append(unavailable_text)
        return "\n\n".join(blocks)

    if not lessons:
        blocks = [str(result.get("message") or "当前课表为空，还没有已报名课程。")]
        if unavailable_text:
            blocks.append(unavailable_text)
        return "\n\n".join(blocks)

    current = result.get("currentLesson")
    current_key = _course_key(current.get("courseId")) if isinstance(current, dict) else None
    risk_scores = {_course_key(item.get("courseId")): item.get("score", 0) for item in risks}
    active = [item for item in lessons if item.get("status") in {0, 1}]
    active.sort(
        key=lambda item: (
            _course_key(item.get("courseId")) != current_key,
            -_non_negative_int(risk_scores.get(_course_key(item.get("courseId")))),
            str(item.get("courseId")),
        )
    )
    shown = active[:5] or lessons[:5]
    summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
    blocks = [
        f"你的学习概览：本周已完成 {summary.get('weekFinishedSections', 0)}/"
        f"{summary.get('weekPlannedSections', 0)} 节，今日获得 {summary.get('todayPoints', 0)} 积分。"
    ]
    for index, lesson in enumerate(shown, 1):
        course_name = lesson.get("courseName") or "未命名课程"
        progress = _percentage(
            _non_negative_int(lesson.get("learnedSections")),
            _non_negative_int(lesson.get("sections")),
        )
        expiry = _date_text(lesson.get("expireTime"))
        latest_section = lesson.get("latestSectionName")
        next_step = (
            f"继续学习“{latest_section}”"
            if latest_section
            else "前往个人中心 > 我的课程继续学习"
        )
        blocks.append(
            f"{index}. **{course_name}**\n"
            f"   - 当前进度：{progress}%\n"
            f"   - 到期时间：{expiry}\n"
            f"   - 下一步：{next_step}"
        )
    if risks:
        top = risks[0]
        blocks.append(f"> 最高优先级风险：{top.get('reason')}。{top.get('nextStep')}。")
    if unavailable_text:
        blocks.append(unavailable_text)
    return "\n\n".join(blocks)


# 计算本周计划完成率、截至今日应学节数及连续未学习天数。
def _plan_progress(plan: dict[str, Any], now: datetime) -> dict[str, Any]:
    week_freq = _non_negative_int(plan.get("weekFreq"))
    learned = _non_negative_int(plan.get("weekLearnedSections"))
    elapsed_days = now.weekday() + 1
    expected = min(week_freq, ceil(week_freq * elapsed_days / 7)) if week_freq else 0
    latest_learn_time = _parse_datetime(plan.get("latestLearnTime"))
    inactive_days = (
        max(0, (now.date() - latest_learn_time.date()).days)
        if latest_learn_time
        else None
    )
    return {
        "weekLearnedSections": learned,
        "completionRate": _percentage(learned, week_freq),
        "expectedSections": expected,
        "behind": week_freq > 0 and learned < expected,
        "inactiveDays": inactive_days,
        "inactive": inactive_days is not None and inactive_days >= INACTIVE_DAYS,
    }


# 提取课程标识和名称，并合并风险提示所需的附加字段。
def _alert_course(item: dict[str, Any], **details: Any) -> dict[str, Any]:
    return {
        "courseId": item.get("courseId"),
        "courseName": item.get("courseName"),
        **details,
    }


# 汇总过期、临期、计划落后和停学风险，按课程及风险类型去重后按评分排序。
def _build_risks(
    lessons: list[dict[str, Any]],
    expiring: list[dict[str, Any]],
    expired: list[dict[str, Any]],
    inactive: list[dict[str, Any]],
    plan_behind: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    lessons_by_course = {_course_key(item.get("courseId")): item for item in lessons}
    risks = []
    definitions = (
        ("EXPIRED", expired, 100),
        ("EXPIRING_SOON", expiring, 95),
        ("PLAN_BEHIND", plan_behind, 80),
        ("INACTIVE", inactive, 70),
    )
    seen: set[tuple[str, str]] = set()
    for risk_type, items, base_score in definitions:
        for item in items:
            key = _course_key(item.get("courseId"))
            dedupe_key = (risk_type, key or "")
            if key is None or dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            lesson = lessons_by_course.get(key, {})
            score = base_score
            if risk_type == "EXPIRING_SOON":
                score -= _non_negative_int(item.get("daysUntilExpiry"))
            risks.append(
                {
                    "riskType": risk_type,
                    "priority": "URGENT" if score >= 95 else "HIGH" if score >= 80 else "MEDIUM",
                    "score": score,
                    "courseId": item.get("courseId"),
                    "courseName": item.get("courseName") or lesson.get("courseName"),
                    "progress": _percentage(
                        _non_negative_int(lesson.get("learnedSections")),
                        _non_negative_int(lesson.get("sections")),
                    ),
                    "expireTime": lesson.get("expireTime"),
                    "reason": _risk_reason(risk_type, item),
                    "nextStep": "前往个人中心 > 我的课程继续学习",
                    "source": {
                        "tool": "query_learning_overview",
                        "source": "learningPlans" if risk_type == "PLAN_BEHIND" else "lessons",
                        "endpoint": SOURCE_META[
                            "learningPlans" if risk_type == "PLAN_BEHIND" else "lessons"
                        ],
                    },
                }
            )
    risks.sort(key=lambda item: (-item["score"], str(item["courseId"]), item["riskType"]))
    return risks


# 根据风险类别生成包含实际天数或学习节数的中文原因。
def _risk_reason(risk_type: str, item: dict[str, Any]) -> str:
    name = item.get("courseName") or "该课程"
    if risk_type == "EXPIRED":
        return f"{name}已过期 {_non_negative_int(item.get('expiredDays'))} 天"
    if risk_type == "EXPIRING_SOON":
        days = _non_negative_int(item.get("daysUntilExpiry"))
        return f"{name}今天到期" if days == 0 else f"{name}将在 {days} 天后到期"
    if risk_type == "PLAN_BEHIND":
        return (
            f"{name}本周计划落后，当前完成 {_non_negative_int(item.get('weekLearnedSections'))}/"
            f"{_non_negative_int(item.get('expectedSections'))} 节"
        )
    return f"{name}已连续 {_non_negative_int(item.get('inactiveDays'))} 天未学习"


# 将单项课程风险渲染为包含进度、到期时间和下一步建议的 Markdown 段落。
def _risk_block(index: int, risk: dict[str, Any]) -> str:
    return (
        f"{index}. **{risk.get('courseName') or '未命名课程'}**（优先级：{risk.get('priority')}）\n"
        f"   - 当前进度：{_non_negative_int(risk.get('progress'))}%\n"
        f"   - 到期时间：{_date_text(risk.get('expireTime'))}\n"
        f"   - 原因：{risk.get('reason')}\n"
        f"   - 下一步：{risk.get('nextStep')}"
    )


# 生成不可用数据源提示，明确学习概览仅包含已成功查询的数据。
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


# 将有效时间格式化为日期文本，缺失时显示未提供。
def _date_text(value: Any) -> str:
    parsed = _parse_datetime(value)
    return parsed.strftime("%Y-%m-%d") if parsed else "未提供"


# 解析 ISO 日期时间并移除时区信息，无法解析时返回空值。
def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


# 从列表中筛选字典条目，非列表输入按空列表处理。
def _dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


# 将有效的非布尔课程标识转换为分组用字符串。
def _course_key(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    return str(value)


# 将输入转为非负整数，布尔值及转换失败的值按零处理。
def _non_negative_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


# 计算四舍五入后的百分比并限制上限为百分之百，总数非正时返回零。
def _percentage(value: int, total: int) -> int:
    if total <= 0:
        return 0
    return min(100, round(value * 100 / total))
